import hashlib
from urllib.parse import urlparse

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.pagination import page as keyset_page
from core.ratelimit import client_ip, rate_limit
from core.redirects import safe_next
from core.rendering import parse_mentions

from .forms import CommentForm, PollForm, PostForm
from .models import Comment, CommentLike, PollOption, Post, PostImage, PostVideo
from .services import notify_mentions, refresh_post_count, sync_hashtags, vote_poll
from .spam import is_likely_spam

COMMENT_SORTS = {
    'top': ('-like_count', 'created_at'),
    'new': ('-created_at', 'id'),
    'old': ('created_at', 'id'),
}
COMMENT_SORT_LABELS = (
    ('top', 'Top'),
    ('new', 'Newest'),
    ('old', 'Oldest'),
)
MAX_COMMENT_DEPTH = 2
TENOR_HOSTS = {'media.tenor.com', 'c.tenor.com'}


def can_view_post(post, user):
    """True, False, or 'anon' when the visitor would have to sign in."""
    if post.state != Post.State.PUBLISHED:
        return bool(user.is_authenticated and post.user_id == user.id)

    from graphs.models import Block, CloseFriend, Follow

    if user.is_authenticated and Block.blocks(user.id, post.user_id):
        return False
    if post.shared_from_id:
        return can_view_post(post.shared_from, user)
    if post.visibility == Post.Visibility.PUBLIC:
        return True
    if not user.is_authenticated:
        return 'anon'
    if post.user_id == user.id:
        return True
    if post.visibility == Post.Visibility.FOLLOWERS:
        return Follow.objects.filter(
            follower=user, following_id=post.user_id
        ).exists()
    if post.visibility == Post.Visibility.CLOSE_FRIENDS:
        return CloseFriend.objects.filter(
            owner_id=post.user_id, friend=user
        ).exists()
    return False


def _post_fragment(request, post):
    return render_to_string(
        'posts/includes/post_card.html', {'post': post}, request=request
    )


def _form_errors(form):
    return '; '.join(
        '%s: %s' % (field, ' '.join(errors)) for field, errors in form.errors.items()
    )


def _handle_images(request, post, existing_count=0):
    from django.conf import settings

    room = settings.MAX_IMAGES_PER_POST - existing_count
    if room <= 0:
        messages.error(request, 'A post can hold %d images at most.' % settings.MAX_IMAGES_PER_POST)
        return

    files = request.FILES.getlist('images')
    alt_texts = request.POST.getlist('image_alt_text')
    if len(files) > room:
        messages.error(
            request,
            'Only the first %d image(s) were attached.' % room,
        )
        files = files[:room]

    for offset, upload in enumerate(files):
        image = PostImage(
            post=post,
            image=upload,
            order=existing_count + offset,
            alt_text=(alt_texts[offset].strip()[:200] if offset < len(alt_texts) else ''),
        )
        try:
            image.full_clean()
            image.save()
        except ValueError as exc:
            messages.error(request, 'Image %d: %s' % (existing_count + offset + 1, exc))


def _handle_video(request, post):
    from core.upload_validation import validate_video_upload

    upload = request.FILES.get('video')
    if not upload:
        return
    if PostVideo.objects.filter(post=post).exists():
        messages.error(request, 'This post already has a video.')
        return
    try:
        validate_video_upload(upload)
    except ValueError as exc:
        messages.error(request, str(exc))
        return
    PostVideo.objects.create(post=post, video=upload)


def _handle_gif_url(request, post):
    """Accept a Tenor GIF URL, and only a Tenor GIF URL."""
    from django.conf import settings

    gif_url = (request.POST.get('gif_url') or '').strip()
    if not gif_url or not settings.TENOR_API_KEY:
        return
    try:
        parsed = urlparse(gif_url)
    except ValueError:
        return
    if parsed.scheme == 'https' and parsed.netloc in TENOR_HOSTS:
        post.gif_url = gif_url[:500]
        post.save(update_fields=['gif_url'])


def _maybe_flag_spam(request, target):
    from moderation.models import Report
    from moderation.services import file_report

    text = getattr(target, 'body', '')
    if text and is_likely_spam(request.user.id, text):
        file_report(
            None,
            target,
            Report.Reason.SPAM,
            details='Flagged automatically by the spam heuristics.',
        )


def _track_body_interests(user, body):
    from core.rendering import parse_hashtags
    from feeds.services import track_interest

    for tag in list(parse_hashtags(body or ''))[:5]:
        track_interest(user, tag)


def _apply_community(request, post):
    community_id = request.POST.get('community_id')
    if not community_id:
        return
    from communities.models import Community
    from communities.services import is_member

    community = Community.objects.filter(id=community_id).first()
    if community and is_member(request.user, community):
        post.community = community


@login_required
@require_POST
@rate_limit(10, 60, 'posts:create')
@transaction.atomic
def create_post(request):
    form = PostForm(request.POST, request.FILES)
    poll_form = PollForm(request.POST)

    if not form.is_valid():
        messages.error(request, 'That post could not be saved: %s' % _form_errors(form))
        return safe_next(request, 'feeds:home')

    post = form.save(commit=False)
    post.user = request.user

    if post.state == Post.State.SCHEDULED:
        if not post.scheduled_at or post.scheduled_at < timezone.now():
            post.state = Post.State.PUBLISHED
            post.scheduled_at = None

    _apply_community(request, post)
    post.save()

    _handle_images(request, post)
    _handle_video(request, post)
    _handle_gif_url(request, post)
    sync_hashtags(post)

    if poll_form.is_valid() and poll_form.has_options():
        poll_form.save_for_post(post)

    if post.state == Post.State.PUBLISHED:
        notify_mentions(request.user, post.body, post)
        _maybe_flag_spam(request, post)
        _track_body_interests(request.user, post.body)
        refresh_post_count(request.user)
        if post.community_id:
            from communities.services import recount

            recount(post.community)

    if post.state == Post.State.DRAFT:
        messages.success(request, 'Saved to drafts.')
    elif post.state == Post.State.SCHEDULED:
        messages.success(request, 'Post scheduled.')
    else:
        messages.success(request, 'Posted.')

    if request.headers.get('HX-Request') == 'true':
        response = HttpResponse(_post_fragment(request, post))
        response['HX-Trigger'] = '{"posts:created": true}'
        return response
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(20, 300, 'posts:edit')
@transaction.atomic
def edit_post(request, pk):
    post = get_object_or_404(Post, pk=pk)
    if post.user_id != request.user.id:
        raise PermissionDenied

    # Captured before the form is bound, because constructing a ModelForm
    # against an instance writes the cleaned values straight onto it.
    previous_body = post.body
    already_mentioned = set(parse_mentions(previous_body))

    form = PostForm(request.POST, request.FILES, instance=post)
    if not form.is_valid():
        messages.error(request, 'That edit could not be saved: %s' % _form_errors(form))
        return safe_next(request, ('posts:detail', {'pk': post.pk}))

    from .models import PostEditHistory

    # Stored only once the edit is known to be valid, otherwise a rejected POST
    # still grows the history table.
    PostEditHistory.objects.create(post=post, body=previous_body)

    updated = form.save(commit=False)
    updated.edited_at = timezone.now()
    updated.save()

    _handle_images(request, updated, existing_count=updated.images.count())
    sync_hashtags(updated)

    # Only the people newly added to the text hear about the edit.
    fresh = [
        name for name in parse_mentions(updated.body) if name not in already_mentioned
    ]
    if fresh:
        notify_mentions(request.user, ' '.join('@%s' % name for name in fresh), updated)

    messages.success(request, 'Post updated.')
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(_post_fragment(request, updated))
    return safe_next(request, ('posts:detail', {'pk': updated.pk}))


@login_required
@require_POST
@rate_limit(20, 3600, 'posts:delete')
@transaction.atomic
def delete_post(request, pk):
    post = get_object_or_404(Post, id=pk)
    if post.user_id != request.user.id:
        raise PermissionDenied

    # Reposts of this post go with it, and the original loses its repost count.
    if post.shared_from_id:
        Post.objects.filter(pk=post.shared_from_id).update(
            repost_count=Greatest(F('repost_count') - 1, Value(0))
        )

    author_id = post.user_id
    community = post.community

    # QuerySet cascades do not emit post_delete for dependent rows. Remove
    # their files explicitly before deleting so bulk and cascade semantics are
    # predictable on every database backend.
    image_paths = list(post.images.values_list('image', flat=True))
    video_path = getattr(getattr(post, 'video', None), 'video', None)
    video_name = getattr(video_path, 'name', '')
    from core.storage import delete_file

    for path in image_paths:
        delete_file(path)
    if video_name:
        delete_file(video_name)
    post.delete()

    refresh_post_count(author_id)
    if community is not None:
        from communities.services import recount

        recount(community)

    messages.success(request, 'Post deleted.')
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 60, 'posts:like')
@transaction.atomic
def post_like(request, pk):
    post = get_object_or_404(Post, id=pk)
    if not can_view_post(post, request.user):
        raise PermissionDenied

    liked = post.likes.filter(id=request.user.id).exists()
    if liked:
        post.likes.remove(request.user)
        Post.objects.filter(pk=post.pk).update(
            like_count=Greatest(F('like_count') - 1, Value(0))
        )
    else:
        post.likes.add(request.user)
        Post.objects.filter(pk=post.pk).update(like_count=F('like_count') + 1)

        from notifications.services import notify

        notify(
            recipient_id=post.user_id,
            actor=request.user,
            verb='like',
            target=post,
            url=('posts:detail', {'pk': post.pk}),
            dedupe_minutes=10,
        )

        from core.rendering import parse_hashtags
        from feeds.services import track_interest

        for tag in list(parse_hashtags(post.body))[:5]:
            track_interest(request.user, tag)

    post.refresh_from_db(fields=['like_count'])
    if request.headers.get('HX-Request') == 'true':
        response = HttpResponse(_post_fragment(request, post))
        response['HX-Trigger'] = '{"posts:liked": true}'
        return response
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(30, 300, 'posts:repost')
@transaction.atomic
def repost(request, pk):
    original = get_object_or_404(Post, id=pk)
    if not can_view_post(original, request.user):
        raise PermissionDenied
    if original.visibility != Post.Visibility.PUBLIC:
        messages.error(request, 'Only public posts can be reposted.')
        return safe_next(request, 'feeds:home')

    existing = Post.objects.filter(
        user=request.user,
        shared_from=original,
        state=Post.State.PUBLISHED,
    ).first()

    if existing:
        existing.delete()
        Post.objects.filter(pk=original.pk).update(
            repost_count=Greatest(F('repost_count') - 1, Value(0))
        )
        message = 'Repost removed.'
    else:
        Post.objects.create(
            user=request.user,
            body='',
            shared_from=original,
            visibility=Post.Visibility.PUBLIC,
        )
        Post.objects.filter(pk=original.pk).update(repost_count=F('repost_count') + 1)
        refresh_post_count(request.user)
        message = 'Reposted.'

    messages.success(request, message)
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse('', headers={'HX-Redirect': reverse('feeds:home')})
    return safe_next(request, 'feeds:home')


def post_show(request, pk):
    post = get_object_or_404(Post.objects.select_related('user', 'user__profile'), id=pk)
    access_result = can_view_post(post, request.user)
    if access_result == 'anon':
        return redirect('%s?next=%s' % (reverse('accounts:login'), request.path))
    if not access_result:
        raise PermissionDenied

    sort = request.GET.get('sort', 'top')
    if sort not in COMMENT_SORTS:
        sort = 'top'

    comments = (
        post.comments.filter(parent=None, is_deleted=False, is_pending=False)
        .select_related('author', 'author__profile')
        .prefetch_related('likes', 'replies__author__profile')
        .order_by(*COMMENT_SORTS[sort])
    )
    comments, next_cursor, has_next = keyset_page(
        comments, request.GET.get('cursor'), 20
    )

    pending = None
    if request.user.is_authenticated:
        if post.user_id == request.user.id:
            pending = (
                post.comments.filter(is_pending=True, is_deleted=False)
                .select_related('author', 'author__profile')
            )
        else:
            # A restricted commenter only ever sees their own hidden comments.
            own = post.comments.filter(
                author=request.user, is_pending=True, is_deleted=False
            )
            if own.exists():
                pending = own.select_related('author', 'author__profile')

    _record_view(request, post)

    meta = None
    if post.visibility == Post.Visibility.PUBLIC and post.state == Post.State.PUBLISHED:
        from seo.views import post_meta

        meta = post_meta(post, request)

    return render(
        request,
        'posts/post_detail.html',
        {
            'post': post,
            'comments': comments,
            'pending_comments': pending,
            'comment_form': CommentForm(),
            'sort': sort,
            'sorts': COMMENT_SORT_LABELS,
            'next_cursor': next_cursor,
            'has_next': has_next,
            'meta': meta,
        },
    )


def _record_view(request, post):
    """One row per reader, so a refresh does not inflate the count."""
    from .models import PostView

    if request.user.is_authenticated:
        fingerprint = 'u%s' % request.user.pk
    else:
        address = client_ip(request)
        agent = request.META.get('HTTP_USER_AGENT', '')
        fingerprint = 'a%s' % hashlib.sha256(
            ('%s|%s' % (address, agent)).encode()
        ).hexdigest()[:32]

    today = timezone.now().date().isoformat()
    key = 'postview:%s:%s:%s' % (post.pk, fingerprint, today)
    from django.core.cache import cache

    if cache.get(key):
        return
    cache.set(key, 1, 86400)

    _, created = PostView.objects.get_or_create(
        post=post,
        fingerprint=fingerprint,
        defaults={'viewer': request.user if request.user.is_authenticated else None},
    )
    if created:
        Post.objects.filter(pk=post.pk).update(view_count=F('view_count') + 1)


@login_required
@require_POST
@rate_limit(20, 60, 'posts:poll_vote')
def poll_vote(request, pk):
    post = get_object_or_404(Post, id=pk)
    if not hasattr(post, 'poll'):
        raise Http404('That post has no poll.')
    if not can_view_post(post, request.user):
        raise PermissionDenied

    option = get_object_or_404(PollOption, id=request.POST.get('option'), poll=post.poll)
    try:
        vote_poll(post, request.user, option)
    except ValueError as exc:
        messages.error(request, str(exc))
        return safe_next(request, ('posts:detail', {'pk': post.pk}))

    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(_post_fragment(request, post))
    return safe_next(request, ('posts:detail', {'pk': post.pk}))


@login_required
@require_POST
@rate_limit(10, 300, 'posts:upload_image')
def upload_post_image(request, pk):
    post = get_object_or_404(Post, id=pk)
    if post.user_id != request.user.id:
        raise PermissionDenied
    _handle_images(request, post, existing_count=post.images.count())
    return safe_next(request, ('posts:detail', {'pk': post.pk}))


@login_required
@require_POST
@rate_limit(20, 60, 'posts:comment')
@transaction.atomic
def comment_create(request, pk):
    post = get_object_or_404(Post, id=pk)
    if not can_view_post(post, request.user):
        raise PermissionDenied
    if not post.user.profile.can_comment(request.user.profile):
        messages.error(request, 'You cannot comment on this post.')
        return safe_next(request, ('posts:detail', {'pk': post.pk}))

    form = CommentForm(request.POST)
    parent = None
    parent_id = request.POST.get('parent')
    if parent_id:
        parent = get_object_or_404(Comment, id=parent_id, post=post)
        if parent.parent_id:
            parent = parent.parent

    if not form.is_valid():
        messages.error(request, 'That comment could not be saved.')
        return safe_next(request, ('posts:detail', {'pk': post.pk}))

    comment = form.save(commit=False)
    comment.post = post
    comment.author = request.user
    comment.parent = parent

    from graphs.models import Restrict

    comment.is_pending = post.user_id != request.user.id and Restrict.objects.filter(
        restrictor=post.user_id, restricted=request.user
    ).exists()
    comment.save()

    Post.objects.filter(pk=post.pk).update(comment_count=F('comment_count') + 1)

    from notifications.services import notify

    if comment.is_pending:
        notify(
            recipient_id=post.user_id,
            actor=request.user,
            verb='comment_pending',
            target=post,
            url=('posts:detail', {'pk': post.pk}),
        )
        messages.info(request, 'Your comment is waiting for the author to approve it.')
    else:
        if parent is not None and parent.author_id != request.user.id:
            notify(
                recipient_id=parent.author_id,
                actor=request.user,
                verb='reply',
                target=parent,
                url=('posts:detail', {'pk': post.pk}),
            )
        if post.user_id != request.user.id:
            notify(
                recipient_id=post.user_id,
                actor=request.user,
                verb='comment',
                target=post,
                url=('posts:detail', {'pk': post.pk}),
            )
        notify_mentions(request.user, comment.body, comment)
        _maybe_flag_spam(request, comment)
    messages.success(request, 'Comment added.')
    return safe_next(request, ('posts:detail', {'pk': post.pk}))


@login_required
@require_POST
@rate_limit(30, 300, 'posts:comment')
def comment_approve(request, pk):
    comment = get_object_or_404(Comment, id=pk, is_pending=True)
    if comment.post.user_id != request.user.id:
        raise PermissionDenied

    comment.is_pending = False
    comment.save(update_fields=['is_pending'])

    from notifications.services import notify

    notify(
        recipient_id=comment.author_id,
        actor=request.user,
        verb='comment',
        target=comment.post,
        url=('posts:detail', {'pk': comment.post_id}),
    )
    messages.success(request, 'Comment approved.')
    return safe_next(request, ('posts:detail', {'pk': comment.post_id}))


@login_required
@require_POST
@rate_limit(30, 300, 'posts:comment')
def comment_edit(request, pk):
    comment = get_object_or_404(Comment, id=pk, is_deleted=False)
    if comment.author_id != request.user.id:
        raise PermissionDenied

    form = CommentForm(request.POST, instance=comment)
    if form.is_valid():
        updated = form.save(commit=False)
        updated.edited_at = timezone.now()
        updated.save()
        notify_mentions(request.user, updated.body, updated)
        messages.success(request, 'Comment updated.')
        return safe_next(request, ('posts:detail', {'pk': comment.post_id}))

    return render(
        request, 'posts/comment_edit.html', {'form': form, 'comment': comment}
    )


@login_required
@require_POST
@rate_limit(30, 300, 'posts:comment')
@transaction.atomic
def comment_delete(request, pk):
    comment = get_object_or_404(Comment, id=pk)
    if comment.author_id != request.user.id and comment.post.user_id != request.user.id:
        raise PermissionDenied

    post_id = comment.post_id
    # Tombstone rather than delete, so replies keep their thread.
    if not comment.is_deleted:
        comment.is_deleted = True
        comment.save(update_fields=['is_deleted'])
        Post.objects.filter(pk=post_id).update(
            comment_count=Greatest(F('comment_count') - 1, Value(0))
        )
    messages.success(request, 'Comment deleted.')
    return safe_next(request, ('posts:detail', {'pk': post_id}))


@login_required
@require_POST
@rate_limit(60, 60, 'posts:comment_like')
@transaction.atomic
def comment_like(request, pk):
    comment = get_object_or_404(Comment, id=pk, is_deleted=False, is_pending=False)
    if not can_view_post(comment.post, request.user):
        raise PermissionDenied

    liked = CommentLike.objects.filter(comment=comment, user=request.user).first()
    if liked:
        liked.delete()
        Comment.objects.filter(pk=comment.pk).update(
            like_count=Greatest(F('like_count') - 1, Value(0))
        )
    else:
        CommentLike.objects.get_or_create(comment=comment, user=request.user)
        Comment.objects.filter(pk=comment.pk).update(like_count=F('like_count') + 1)

        from notifications.services import notify

        notify(
            recipient_id=comment.author_id,
            actor=request.user,
            verb='comment_like',
            target=comment,
            url=('posts:detail', {'pk': comment.post_id}),
            dedupe_minutes=10,
        )

    comment.refresh_from_db(fields=['like_count'])
    if request.headers.get('HX-Request') == 'true':
        return render(request, 'posts/includes/comment.html', {'comment': comment})
    return safe_next(request, ('posts:detail', {'pk': comment.post_id}))


@login_required
def comment_likes_list(request, pk):
    comment = get_object_or_404(Comment, id=pk, is_deleted=False)
    if not can_view_post(comment.post, request.user):
        raise PermissionDenied

    likers = (
        comment.likes.select_related('user', 'user__profile')
        .order_by('-commentlike__created_at')[:200]
    )
    return render(
        request, 'posts/comment_likes.html', {'comment': comment, 'likers': likers}
    )


@login_required
def my_drafts(request):
    posts = (
        Post.objects.filter(user=request.user)
        .exclude(state=Post.State.PUBLISHED)
        .exclude(state=Post.State.REMOVED)
        .prefetch_related('images')
        .order_by('-updated_at')
    )
    return render(request, 'posts/drafts.html', {'posts': posts})


@login_required
@require_POST
@rate_limit(30, 300, 'posts:draft')
@transaction.atomic
def draft_publish(request, pk):
    post = get_object_or_404(Post, id=pk, user=request.user)
    if post.state not in (Post.State.DRAFT, Post.State.SCHEDULED):
        raise PermissionDenied

    post.state = Post.State.PUBLISHED
    post.scheduled_at = None
    post.save(update_fields=['state', 'scheduled_at', 'updated_at'])
    sync_hashtags(post)
    notify_mentions(request.user, post.body, post)
    refresh_post_count(request.user)
    if post.community_id:
        from communities.services import recount

        recount(post.community)

    messages.success(request, 'Post published.')
    return safe_next(request, ('posts:detail', {'pk': post.pk}))


@login_required
def edit_history(request, pk):
    """Previous revisions are the author's own record, not a public one.

    can_view_post returns True for anyone when a post is public, and an old
    body is exactly the text somebody edited out.
    """
    post = get_object_or_404(Post, id=pk)
    if post.user_id != request.user.id and not request.user.is_staff:
        raise PermissionDenied

    history = post.edit_history.all()
    return render(
        request, 'posts/history.html', {'post': post, 'history': history}
    )


@login_required
@require_POST
@rate_limit(60, 300, 'posts:share')
def share_post(request, pk):
    """Records a share and redirects back with the permalink available to copy."""
    post = get_object_or_404(Post, id=pk)
    if not can_view_post(post, request.user):
        raise PermissionDenied

    request.session['last_share_url'] = request.build_absolute_uri(
        reverse('posts:detail', args=[post.pk])
    )
    return safe_next(request, ('posts:detail', {'pk': post.pk}))


@login_required
@require_POST
@rate_limit(30, 300, 'posts:pin')
def pin_post(request, pk):
    """Pin one of your own posts to the top of your profile."""
    post = get_object_or_404(Post, id=pk)
    if post.user_id != request.user.id:
        raise PermissionDenied

    profile = request.user.profile
    profile.pinned_post = None if profile.pinned_post_id == post.pk else post
    profile.save(update_fields=['pinned_post'])
    return safe_next(request, ('accounts:profile', {'username': request.user.username}))


@login_required
@require_POST
@rate_limit(30, 300, 'posts:analytics')
def post_analytics(request, pk):
    """Per-author stats for one post."""
    from django.db.models import Count

    post = get_object_or_404(Post, id=pk)
    if post.user_id != request.user.id:
        raise PermissionDenied

    comments = post.comments.filter(is_deleted=False).aggregate(total=Count('id'))
    return render(
        request,
        'posts/analytics.html',
        {
            'post': post,
            'comment_total': comments['total'] or 0,
            'unique_viewers': post.views.count(),
        },
    )
