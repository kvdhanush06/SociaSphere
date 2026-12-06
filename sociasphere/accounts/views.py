from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.html import urlencode
from django.views.decorators.http import require_POST

from core.pagination import page
from core.ratelimit import rate_limit
from core.redirects import safe_next

from .forms import ProfileEditForm, SignUpForm
from .models import Profile

PROFILE_TABS = (
    ('posts', 'Posts'),
    ('media', 'Media'),
    ('likes', 'Likes'),
    ('activity', 'Activity'),
)
PROFILE_TAB_NAMES = {name for name, _ in PROFILE_TABS}


def can_view_profile(viewer, profile):
    if viewer.is_authenticated and profile.user_id == viewer.id:
        return True
    if viewer.is_authenticated and _blocked_either_way(viewer.id, profile.user_id):
        return False
    if not profile.is_private:
        return True
    if not viewer.is_authenticated:
        return False
    from graphs.models import Follow

    return Follow.objects.filter(follower=viewer, following_id=profile.user_id).exists()


def _blocked_either_way(user_a, user_b):
    from graphs.models import Block

    return Block.blocks(user_a, user_b)


def register_user(request):
    if request.user.is_authenticated:
        return redirect('feeds:home')
    form = SignUpForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, 'Welcome to SociaSphere. Your account is ready.')
        return redirect('feeds:home')
    return render(request, 'accounts/register.html', {'form': form})


class SociaLoginView(LoginView):
    template_name = 'accounts/login.html'
    redirect_authenticated_user = True

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['request'] = self.request
        return kwargs


@login_required
@require_POST
def logout_user(request):
    logout(request)
    messages.success(request, 'You are signed out.')
    return redirect('feeds:home')


class SociaPasswordChangeView(PasswordChangeView):
    template_name = 'accounts/password_change.html'
    success_url = reverse_lazy('accounts:settings')


def _get_profile_by_username(username):
    return get_object_or_404(
        Profile.objects.select_related('user'), user__username__iexact=username
    )


def _profile_posts_queryset(profile):
    from posts.models import Post

    return (
        Post.objects.filter(user_id=profile.user_id, state=Post.State.PUBLISHED)
        .select_related('user', 'user__profile', 'shared_from', 'shared_from__user')
        .prefetch_related(
            'images', 'video', 'poll__options', 'post_hashtags__hashtag', 'likes'
        )
        .order_by('-created_at', '-id')
    )


def _visible_posts(queryset, viewer):
    from graphs.models import Block
    from posts.models import Post

    visible = Q(visibility=Post.Visibility.PUBLIC)
    visible &= (
        Q(shared_from__isnull=True)
        | Q(
            shared_from__state=Post.State.PUBLISHED,
            shared_from__visibility=Post.Visibility.PUBLIC,
        )
    )
    if viewer.is_authenticated:
        visible |= Q(user_id=viewer.pk)
        visible |= Q(
            visibility=Post.Visibility.FOLLOWERS,
            user__follower_edges__follower_id=viewer.pk,
        )
        visible |= Q(
            visibility=Post.Visibility.CLOSE_FRIENDS,
            user__close_friends__friend_id=viewer.pk,
        )

        blocked_authors = Block.objects.filter(
            Q(blocker=viewer) | Q(blocked=viewer)
        )
        blocked_ids = set(
            blocked_authors.filter(blocker=viewer).values_list('blocked_id', flat=True)
        )
        blocked_ids.update(
            blocked_authors.filter(blocked=viewer).values_list('blocker_id', flat=True)
        )
        return queryset.filter(visible).exclude(
            ~Q(user_id=viewer.pk), user_id__in=blocked_ids
        ).filter(
            Q(shared_from__isnull=True)
            | ~Q(shared_from__user_id__in=blocked_ids)
        ).distinct()
    return queryset.filter(visible).distinct()


def profile_view(request, username):
    profile = _get_profile_by_username(username)
    viewer = request.user

    if not can_view_profile(viewer, profile):
        # A private profile gets the same treatment as a missing one. Telling
        # the two apart tells an anonymous visitor which usernames exist.
        return render(request, 'accounts/private_profile.html', status=404)

    from posts.models import Post

    tab = request.GET.get('tab', 'posts')
    if tab not in PROFILE_TAB_NAMES:
        tab = 'posts'

    posts, comments = None, None
    next_cursor, has_next = None, False
    cursor = request.GET.get('cursor')

    if tab == 'media':
        queryset = _visible_posts(
            _profile_posts_queryset(profile).filter(images__isnull=False).distinct(),
            viewer,
        )
        posts, next_cursor, has_next = page(queryset, cursor, 12)
    elif tab == 'likes':
        if profile.show_activity or profile.user_id == getattr(viewer, 'id', None):
            queryset = (
                profile.user.post_likes.filter(state=Post.State.PUBLISHED)
                .select_related('user', 'user__profile')
                .prefetch_related('images', 'likes')
                .order_by('-created_at', '-id')
            )
            queryset = _visible_posts(queryset, viewer)
            posts, next_cursor, has_next = page(queryset, cursor, 12)
        else:
            tab = 'posts'
            posts, next_cursor, has_next = page(
                _visible_posts(_profile_posts_queryset(profile), viewer), cursor, 12
            )
    elif tab == 'activity':
        if profile.show_activity or profile.user_id == getattr(viewer, 'id', None):
            from posts.models import Comment

            comments = (
                Comment.objects.filter(
                    author=profile.user,
                    is_deleted=False,
                    is_pending=False,
                    post__state=Post.State.PUBLISHED,
                    post__in=_visible_posts(Post.objects.all(), viewer),
                )
                .select_related('post', 'post__user')
                .order_by('-created_at')[:50]
            )
    else:
        posts, next_cursor, has_next = page(
            _visible_posts(_profile_posts_queryset(profile), viewer), cursor, 12
        )

    pinned = None
    if profile.pinned_post_id and profile.pinned_post.user_id == profile.user_id:
        pinned = _visible_posts(
            Post.objects.filter(
                pk=profile.pinned_post_id,
                user_id=profile.user_id,
                state=Post.State.PUBLISHED,
            ),
            viewer,
        ).first()

    featured = _visible_posts(
        profile.featured_posts.filter(state=Post.State.PUBLISHED)
        .select_related('user', 'user__profile')
        .prefetch_related('images', 'poll__options', 'post_hashtags__hashtag', 'likes'),
        viewer,
    )

    is_following = has_requested = False
    if viewer.is_authenticated and viewer.id != profile.user_id:
        from graphs.models import Follow, FollowRequest

        is_following = Follow.objects.filter(
            follower=viewer, following=profile.user
        ).exists()
        has_requested = FollowRequest.objects.filter(
            requester=viewer,
            target=profile.user,
            status=FollowRequest.Status.PENDING,
        ).exists()

    meta = None
    if not profile.is_private:
        from seo.views import profile_meta

        meta = profile_meta(profile, request)

    return render(
        request,
        'accounts/profile.html',
        {
            'profile': profile,
            'tab': tab,
            'profile_tabs': PROFILE_TABS,
            'posts': posts,
            'comments': comments,
            'pinned': pinned,
            'featured': featured,
            'is_following': is_following,
            'has_requested': has_requested,
            'next_url': profile_next_url(profile, tab, next_cursor),
            'has_next': has_next,
            'meta': meta,
        },
    )


def profile_next_url(profile, tab, cursor):
    if not cursor:
        return ''
    return '%s?%s' % (
        reverse('accounts:profile', args=[profile.user.username]),
        urlencode({'tab': tab, 'cursor': cursor}),
    )


def _follow_list(request, username, edge_filter, title, user_field):
    profile = _get_profile_by_username(username)
    if not can_view_profile(request.user, profile):
        raise PermissionDenied

    from graphs.models import Follow

    # Someone who blocked either party has no business seeing the list.
    follow_edges = Follow.objects.filter(**edge_filter(profile.user))
    if request.user.is_authenticated and request.user.id != profile.user_id:
        hidden = _blocked_ids(request.user.id)
        follow_edges = follow_edges.exclude(
            **{f'{user_field}__id__in': hidden}
        )
    follow_edges = (
        follow_edges.select_related(f'{user_field}', f'{user_field}__profile')
        .order_by('-created_at')
    )
    people = [getattr(edge, user_field) for edge in follow_edges]

    return render(
        request,
        'accounts/follow_list.html',
        {
            'profile': profile,
            'list_title': title,
            'people': people,
        },
    )


def _blocked_ids(viewer_id):
    from graphs.models import Block

    blocked = list(
        Block.objects.filter(blocker_id=viewer_id).values_list('blocked_id', flat=True)
    )
    blockers = list(
        Block.objects.filter(blocked_id=viewer_id).values_list('blocker_id', flat=True)
    )
    return set(blocked) | set(blockers)


def followers_view(request, username):
    return _follow_list(
        request, username, lambda user: {'following': user}, 'Followers', 'follower'
    )


def following_view(request, username):
    return _follow_list(
        request, username, lambda user: {'follower': user}, 'Following', 'following'
    )


@login_required
def settings_view(request):
    profile = get_object_or_404(Profile, user=request.user)
    form = ProfileEditForm(request.POST or None, request.FILES or None, instance=profile)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Profile updated.')
        return redirect('accounts:settings')
    return render(request, 'accounts/settings.html', {'form': form})


@login_required
@require_POST
@rate_limit(30, 60, 'accounts:set_theme')
def set_theme(request):
    theme = request.POST.get('theme', 'light')
    if theme not in dict(Profile.Theme.choices):
        theme = Profile.Theme.LIGHT
    Profile.objects.filter(user=request.user).update(theme=theme)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(30, 300, 'accounts:pin')
def pin_post(request):
    from posts.models import Post

    post = get_object_or_404(Post, id=request.POST.get('post_id'))
    if post.user_id != request.user.id:
        raise PermissionDenied

    profile = request.user.profile
    if profile.pinned_post_id == post.id:
        profile.pinned_post = None
        message = 'Post unpinned.'
    else:
        profile.pinned_post = post
        message = 'Post pinned to your profile.'
    profile.save(update_fields=['pinned_post'])
    messages.success(request, message)
    return safe_next(request, ('accounts:profile', {'username': request.user.username}))


@login_required
@require_POST
@rate_limit(30, 300, 'accounts:feature')
def toggle_featured(request):
    from posts.models import Post

    post = get_object_or_404(Post, id=request.POST.get('post_id'))
    if post.user_id != request.user.id:
        raise PermissionDenied

    profile = request.user.profile
    if profile.featured_posts.filter(id=post.id).exists():
        profile.featured_posts.remove(post)
        message = 'Post removed from featured.'
    elif profile.featured_posts.count() >= 5:
        messages.error(request, 'You can feature at most 5 posts.')
        return safe_next(request, ('accounts:profile', {'username': request.user.username}))
    else:
        profile.featured_posts.add(post)
        message = 'Post featured on your profile.'
    messages.success(request, message)
    return safe_next(request, ('accounts:profile', {'username': request.user.username}))


@login_required
@require_POST
@rate_limit(10, 60, 'accounts:sync_skills')
def sync_skills_to_cloud(request):
    profile = request.user.profile
    success = profile.sync_skills_to_cloud()
    if success:
        messages.success(request, 'Skills synced to cloud.')
    else:
        messages.error(request, 'Skills sync failed. Check your connection.')
    return safe_next(request, 'accounts:settings')


@login_required
@require_POST
@rate_limit(10, 60, 'accounts:pull_skills')
def pull_skills_from_cloud(request):
    profile = request.user.profile
    skills = profile.pull_skills_from_cloud()
    if skills != profile.skill_list:
        messages.success(request, 'Skills updated from cloud.')
    else:
        messages.info(request, 'No changes to pull from cloud.')
    return safe_next(request, 'accounts:settings')
