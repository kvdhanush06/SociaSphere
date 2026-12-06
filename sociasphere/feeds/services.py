from datetime import datetime

from django.core.cache import cache
from django.db.models import Count, F, Q
from django.utils import timezone

from core.pagination import decode_cursor, encode_cursor
from graphs.models import Block, CloseFriend, Follow, Mute
from posts.models import Post

TRENDING_CACHE_SECONDS = 300
INTEREST_CACHE_SECONDS = 60 * 60 * 24 * 14
MAX_INTERESTS = 30
RANKING_POLICY_VERSION = 1
RANK_CANDIDATES = 500
PERSONALIZED_CANDIDATES = 600
LIKE_WEIGHT = 2
COMMENT_WEIGHT = 3
REPOST_WEIGHT = 4


def _base_queryset():
    return (
        Post.objects.filter(state=Post.State.PUBLISHED)
        .filter(
            Q(shared_from__isnull=True)
            | Q(
                shared_from__state=Post.State.PUBLISHED,
                shared_from__visibility=Post.Visibility.PUBLIC,
            )
        )
        .select_related(
            'user',
            'user__profile',
            'shared_from',
            'shared_from__user',
            'shared_from__user__profile',
            'community',
        )
        .prefetch_related(
            'images', 'video', 'poll__options', 'post_hashtags__hashtag', 'likes'
        )
    )


def hidden_author_ids(user):
    """Ids of authors *user* must not see: blocked, blocked by, or muted."""
    blocked = Block.objects.filter(blocker=user).values_list('blocked_id', flat=True)
    blockers = Block.objects.filter(blocked=user).values_list('blocker_id', flat=True)
    muted = Mute.objects.filter(muter=user).values_list('muted_id', flat=True)
    return set(blocked) | set(blockers) | set(muted)


def _exclude_hidden(queryset, user):
    hidden = hidden_author_ids(user)
    if hidden:
        queryset = queryset.exclude(user_id__in=hidden).filter(
            Q(shared_from__isnull=True) | ~Q(shared_from__user_id__in=hidden)
        )
    return queryset


def following_feed(user):
    """Posts from the people *user* follows, plus their own.

    A close-friends post is visible when the author has *user* on their own
    close-friends list. Reading the viewer's list instead would make the
    setting mean something different here than it does on the post page.
    """
    followed_ids = Follow.objects.filter(follower=user).values('following')
    close_friend_authors = CloseFriend.objects.filter(friend=user).values('owner')

    visible = (
        Q(visibility=Post.Visibility.PUBLIC)
        | Q(user=user)
        | Q(visibility=Post.Visibility.FOLLOWERS, user__in=followed_ids)
        | Q(visibility=Post.Visibility.CLOSE_FRIENDS, user__in=close_friend_authors)
    )

    queryset = _base_queryset().filter(
        visible & (Q(user=user) | Q(user__in=followed_ids))
    )
    return _exclude_hidden(queryset, user).order_by('-created_at', '-id')


def explore_feed(user=None):
    """Public posts from anywhere, minus anything the viewer filtered out."""
    queryset = _base_queryset().filter(
        visibility=Post.Visibility.PUBLIC, community__isnull=True
    )
    if user is not None and user.is_authenticated:
        queryset = _exclude_hidden(queryset, user)
    return queryset.order_by('-created_at', '-id')


def community_feed(community, user=None):
    """A community's own posts, filtered by post visibility as well as state.

    The community feed is a public URL, so a followers-only post dropped into a
    public community would otherwise be readable by anyone.
    """
    queryset = _base_queryset().filter(
        community=community,
        state=Post.State.PUBLISHED,
        visibility=Post.Visibility.PUBLIC,
    )
    if user is not None and user.is_authenticated:
        queryset = _exclude_hidden(queryset, user)
    return queryset.order_by('-created_at', '-id')


def engagement_terms():
    return (
        F('like_count') * LIKE_WEIGHT
        + F('comment_count') * COMMENT_WEIGHT
        + F('repost_count') * REPOST_WEIGHT
    )


def _engagement(post):
    return (
        post.like_count * LIKE_WEIGHT
        + post.comment_count * COMMENT_WEIGHT
        + post.repost_count * REPOST_WEIGHT
    )


def _recency_decay(post, now):
    age_hours = max(0.0, (now - post.created_at).total_seconds() / 3600.0)
    return 1.0 / (1.0 + age_hours / 24.0)


def ranked_feed(user=None, limit=RANK_CANDIDATES):
    """Explore ordering: engagement weighted by recency decay.

    Scoring runs in Python over the newest *limit* posts rather than in SQL so
    the same formula behaves identically on SQLite and Postgres. The tradeoff
    is a fixed candidate window: a post only surfaces once newer posts push it
    out of that window.
    """
    candidates = list(explore_feed(user)[:limit])
    now = timezone.now()
    return sorted(
        candidates,
        key=lambda post: (_engagement(post) * _recency_decay(post, now),
                          post.created_at,
                          post.id),
        reverse=True,
    )


def ranked_feed_page(user, cursor, page_size):
    """Ranked paging.

    Scores are recomputed on every request, so the cursor identifies the row it
    stopped at by (created_at, id) and carries the score only as a fallback for
    when that row has moved or dropped out of the window.
    """
    scored = ranked_feed(user)
    if not scored:
        return [], None, False

    now = timezone.now()
    ranked = [
        (_engagement(post) * _recency_decay(post, now), post) for post in scored
    ]

    start = _resume_index(
        ranked,
        cursor,
        identity=lambda row: (row[1].created_at, row[1].id),
        order=lambda row: row[0],
    )

    window = [post for _, post in ranked[start : start + page_size]]
    has_next = start + page_size < len(ranked)
    next_cursor = None
    if has_next and window:
        next_cursor = _rank_cursor(
            ranked[start + page_size - 1][0], window[-1]
        )
    return window, next_cursor, has_next


def trending_post_ids(limit=20, window_hours=24):
    cache_key = 'trending:posts:v%d:%d:%d' % (
        RANKING_POLICY_VERSION,
        limit,
        window_hours,
    )
    ids = cache.get(cache_key)
    if ids is None:
        cutoff = timezone.now() - timezone.timedelta(hours=window_hours)
        ids = list(
            explore_feed()
            .filter(created_at__gte=cutoff)
            .annotate(engagement=engagement_terms())
            .filter(engagement__gt=0)
            .order_by('-engagement', '-created_at')
            .values_list('id', flat=True)[:limit]
        )
        cache.set(cache_key, ids, TRENDING_CACHE_SECONDS)
    return ids


def trending_posts(user=None, limit=20):
    """The trending ranking is global; the viewer's block filter applies here."""
    ids = trending_post_ids(limit=limit)
    if not ids:
        return []
    queryset = _base_queryset().filter(id__in=ids)
    if user is not None and user.is_authenticated:
        queryset = _exclude_hidden(queryset, user)
    found = {post.id: post for post in queryset}
    return [found[pk] for pk in ids if pk in found]


def recommended_users(user, limit=6):
    """People followed by people you follow, topped up with public accounts."""
    from accounts.models import Profile

    following_ids = list(
        Follow.objects.filter(follower=user).values_list('following', flat=True)
    )
    base = Profile.objects.exclude(user=user).filter(
        is_private=False, suspended_until__isnull=True
    ).exclude(user_id__in=hidden_author_ids(user))

    if not following_ids:
        return (
            base.order_by('-follower_count', '-user__date_joined')
            .select_related('user')[:limit]
        )

    mutuals = (
        Follow.objects.filter(follower_id__in=following_ids)
        .exclude(following_id=user.id)
        .exclude(following_id__in=following_ids)
        .values('following')
        .annotate(mutual_count=Count('following'))
        .order_by('-mutual_count')
    )

    ranked = Q()
    for row in mutuals[: limit * 3]:
        ranked |= Q(user_id=row['following'])

    if not ranked:
        return base.order_by('-follower_count').select_related('user')[:limit]
    return base.filter(ranked).order_by('-follower_count').select_related('user')[:limit]


def get_interest_vector(user):
    profile = getattr(user, 'profile', None)
    declared = set(profile.skill_list) if profile else set()
    tracked = set(cache.get('interests:%s' % user.id) or [])
    return {tag.lower().lstrip('#') for tag in declared | tracked}


def track_interest(user, hashtag_name):
    if not getattr(user, 'is_authenticated', False):
        return
    key = 'interests:%s' % user.id
    tags = list(cache.get(key) or [])
    name = hashtag_name.lower().lstrip('#')
    if name in tags:
        tags.remove(name)
    tags.insert(0, name)
    cache.set(key, tags[:MAX_INTERESTS], INTEREST_CACHE_SECONDS)


def personalized_feed(user, cursor=None, page_size=15):
    """Blend interest match, social proximity, engagement and recency."""
    interests = get_interest_vector(user)
    candidates = list(explore_feed(user)[:PERSONALIZED_CANDIDATES])
    if not candidates:
        return [], None, False

    following = set(
        Follow.objects.filter(follower=user).values_list('following', flat=True)
    )
    friends_of_friends = set(
        Follow.objects.filter(follower_id__in=following).values_list(
            'following', flat=True
        )
    )

    now = timezone.now()
    scored = []
    for post in candidates:
        tags = {link.hashtag.name for link in post.post_hashtags.all()}
        interest_match = len(tags & interests) / max(1, len(tags))
        # Clamped so one popular post cannot dominate the sum on its own.
        engagement = min(_engagement(post) / 100.0, 1.0)

        if post.user_id == user.id or post.user_id in following:
            social = 1.0
        elif post.user_id in friends_of_friends:
            social = 0.6
        else:
            social = 0.0

        score = (
            0.30 * interest_match
            + 0.25 * social
            + 0.25 * engagement
            + 0.20 * _recency_decay(post, now)
        )
        scored.append((score, post.created_at, post.id, post))

    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)

    start = _resume_index(
        scored,
        cursor,
        identity=lambda item: (item[1], item[2]),
        order=lambda item: item[0],
    )

    window = scored[start : start + page_size]
    has_next = start + page_size < len(scored)
    next_cursor = None
    if has_next and window:
        score, created, pk, post = window[-1]
        next_cursor = _rank_cursor(score, post)
    return [item[3] for item in window], next_cursor, has_next


def _rank_cursor(score, post):
    # repr() round-trips a float exactly, which %.6f does not: posts created in
    # the same instant all score almost the same, and a rounded cursor makes
    # every page resume at the top of the list.
    return '%r~%s~%d' % (score, post.created_at.isoformat(), post.id)


def _parse_rank_cursor(cursor):
    try:
        score_raw, created_raw, pk_raw = cursor.split('~')
        return float(score_raw), datetime.fromisoformat(created_raw), int(pk_raw)
    except (ValueError, TypeError):
        return None


def _resume_index(rows, cursor, identity, order):
    """Index of the first row after the cursor in a descending list.

    Prefers the exact row the cursor names, because the score is recomputed on
    every request and can move a row a place or two between page loads. The
    score comparison is only the fallback for a row that is gone.
    """
    if not cursor:
        return 0

    parsed = _parse_rank_cursor(cursor)
    if parsed is None:
        return 0
    score, created_at, pk = parsed

    for index, row in enumerate(rows):
        if identity(row) == (created_at, pk):
            return index + 1

    for index, row in enumerate(rows):
        if order(row) < score:
            return index
    return len(rows)


__all__ = [
    'community_feed',
    'encode_cursor',
    'decode_cursor',
    'explore_feed',
    'following_feed',
    'get_interest_vector',
    'personalized_feed',
    'ranked_feed',
    'ranked_feed_page',
    'recommended_users',
    'track_interest',
    'trending_post_ids',
    'trending_posts',
]
