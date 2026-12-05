from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count, IntegerField, Q, Value
from django.shortcuts import render
from django.utils import timezone

from accounts.models import Profile
from graphs.services import visible_authors_filter
from posts.models import Hashtag, Post

PAGE_SIZE = 20
MAX_QUERY_LENGTH = 80
MIN_QUERY_LENGTH = 2
SEARCH_TYPES = ('posts', 'users', 'tags', 'communities', 'creators')
TRENDING_CACHE_SECONDS = 600


def _normalise(query):
    """Trim and cap the query before it reaches any LIKE clause."""
    cleaned = ' '.join((query or '').split())[:MAX_QUERY_LENGTH]
    return cleaned


def search(request):
    query = _normalise(request.GET.get('q'))
    search_type = request.GET.get('type', 'posts')
    if search_type not in SEARCH_TYPES:
        search_type = 'posts'

    results = {name: None for name in SEARCH_TYPES}
    if len(query) < MIN_QUERY_LENGTH:
        return render(
            request,
            'discovery/search.html',
            {
                'query': query,
                'search_type': search_type,
                'results': results,
                'too_short': bool(query),
                'search_types': SEARCH_TYPES,
            },
        )

    viewer = request.user if request.user.is_authenticated else None

    if search_type == 'users':
        queryset = Profile.objects.filter(
            Q(user__username__icontains=query)
            | Q(user__first_name__icontains=query)
            | Q(user__last_name__icontains=query)
            | Q(profile_bio__icontains=query),
            is_private=False,
            suspended_until__isnull=True,
        ).select_related('user')
        if viewer is not None:
            from graphs.models import Block

            queryset = queryset.exclude(user_id__in=hidden_author_ids(viewer))
        items = queryset.order_by('-follower_count')

    elif search_type == 'creators':
        # Creators are the accounts that actually publish, ranked by output.
        queryset = (
            Profile.objects.filter(
                Q(user__username__icontains=query)
                | Q(user__first_name__icontains=query)
                | Q(profile_bio__icontains=query)
                | Q(skills__icontains=query),
                is_private=False,
                suspended_until__isnull=True,
            )
            .annotate(published=Count('user__posts', distinct=True))
            .filter(published__gt=0)
            .select_related('user')
            .order_by('-published', '-follower_count')
        )
        if viewer is not None:
            queryset = queryset.exclude(user_id__in=hidden_author_ids(viewer))
        items = queryset

    elif search_type == 'tags':
        items = (
            Hashtag.objects.filter(name__istartswith=query.lower())
            .annotate(post_total=Count('post_hashtags', distinct=True))
            .order_by('-post_total')
        )

    elif search_type == 'communities':
        from communities.models import Community

        items = Community.objects.filter(
            Q(name__icontains=query) | Q(description__icontains=query),
            visibility=Community.Visibility.PUBLIC,
        ).order_by('-member_count')

    else:
        search_type = 'posts'
        queryset = Post.objects.filter(
            state=Post.State.PUBLISHED,
            visibility=Post.Visibility.PUBLIC,
            body__icontains=query,
        ).select_related('user', 'user__profile')
        queryset = queryset.filter(visible_authors_filter(viewer)) if viewer else queryset
        items = queryset.prefetch_related(
            'images', 'poll__options', 'post_hashtags__hashtag', 'likes'
        ).order_by('-created_at', '-id')

    results[search_type] = Paginator(items, PAGE_SIZE).get_page(
        request.GET.get('page', 1)
    )

    return render(
        request,
        'discovery/search.html',
        {
            'query': query,
            'search_type': search_type,
            'results': results,
            'too_short': False,
            'search_types': SEARCH_TYPES,
        },
    )


def hidden_author_ids(viewer):
    from graphs.models import Block

    blocked = Block.objects.filter(blocker=viewer).values_list('blocked_id', flat=True)
    blockers = Block.objects.filter(blocked=viewer).values_list('blocker_id', flat=True)
    return set(blocked) | set(blockers)


def hashtag_page(request, tag):
    tag_name = tag.lower()[:50]
    hashtag = Hashtag.objects.filter(name=tag_name).first()

    posts = []
    if hashtag is not None:
        queryset = (
            Post.objects.filter(
                post_hashtags__hashtag=hashtag,
                state=Post.State.PUBLISHED,
                visibility=Post.Visibility.PUBLIC,
            )
            .select_related('user', 'user__profile')
            .prefetch_related('images', 'likes')
            .order_by('-created_at', '-id')
        )
        if request.user.is_authenticated:
            queryset = queryset.filter(visible_authors_filter(request.user))
        posts = queryset[:60]

    meta = None
    if hashtag is not None:
        from seo.views import hashtag_meta

        meta = hashtag_meta(tag_name, request)

    return render(
        request,
        'discovery/hashtag.html',
        {'tag': tag_name, 'hashtag': hashtag, 'posts': posts, 'meta': meta},
    )


def trending_topics(request):
    cache_key = 'trending:topics'
    names = cache.get(cache_key)
    if names is None:
        cutoff = timezone.now() - timezone.timedelta(days=7)
        names = list(
            Hashtag.objects.filter(post_hashtags__post__created_at__gte=cutoff)
            .annotate(recent_posts=Count('post_hashtags', distinct=True))
            .order_by('-recent_posts')
            .values_list('name', flat=True)[:10]
        )
        cache.set(cache_key, names, TRENDING_CACHE_SECONDS)

    tags = Hashtag.objects.filter(name__in=names)
    ordered = sorted(tags, key=lambda tag: names.index(tag.name))
    return render(request, 'discovery/trending_topics.html', {'tags': ordered})


@login_required
def suggested_communities(request):
    from communities.models import Community
    from graphs.models import Follow

    following_ids = list(
        Follow.objects.filter(follower=request.user).values_list('following', flat=True)
    )
    queryset = Community.objects.filter(visibility=Community.Visibility.PUBLIC)
    if following_ids:
        queryset = queryset.annotate(
            overlap=Count(
                'memberships', filter=Q(memberships__user_id__in=following_ids)
            )
        ).order_by('-overlap', '-member_count')
    else:
        queryset = queryset.annotate(overlap=Value(0, output_field=IntegerField()))
        queryset = queryset.order_by('-member_count')

    return render(
        request,
        'discovery/suggested_communities.html',
        {'communities': queryset[:12]},
    )