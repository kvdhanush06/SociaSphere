import json

from django.utils import timezone

MAX_ROWS_PER_SECTION = 20000
EXPORT_VERSION = 1


def _iso(value):
    return value.isoformat() if value else None


def _chunked(rows):
    yield '['
    for index, row in enumerate(rows):
        if index:
            yield ','
        yield json.dumps(row, default=str)
    yield ']'


def _chunked_formatted(rows):
    """Yield JSON array with indentation for readable streaming output."""
    yield '['
    for index, row in enumerate(rows):
        if index:
            yield ',\n'
        yield '      '
        yield json.dumps(row, default=str, indent=2).lstrip()
    yield '\n    ]'


def user_export_data(user):
    """Yield the user's data as one JSON document.

    Counts are taken once per section rather than inside the loop; the earlier
    version called .count() for every row, which turned a large export into
    tens of thousands of extra queries.
    """
    from communities.models import CommunityMember
    from graphs.models import Block, CloseFriend, Follow, FollowRequest, Mute, Restrict
    from messaging.models import ConversationMember, Message
    from notifications.models import Notification
    from posts.models import Comment, CommentLike, Poll, PollVote, Post

    profile = getattr(user, 'profile', None)

    yield '{\n'
    yield '  "export_version": %d,\n' % EXPORT_VERSION
    yield '  "generated_at": "%s",\n' % timezone.now().isoformat()
    yield '  "account": \n'
    yield '    '
    yield json.dumps(
        {
            'id': user.pk,
            'username': user.username,
            'email': user.email,
            'first_name': user.first_name,
            'last_name': user.last_name,
            'is_active': user.is_active,
            'date_joined': _iso(user.date_joined),
            'last_login': _iso(user.last_login),
            'bio': getattr(profile, 'profile_bio', '') or '',
            'location': getattr(profile, 'location', '') or '',
            'skills': getattr(profile, 'skills', '') or '',
            'links': {
                'homepage': getattr(profile, 'homepage_link', '') or '',
                'facebook': getattr(profile, 'facebook_link', '') or '',
                'instagram': getattr(profile, 'instagram_link', '') or '',
                'linkedin': getattr(profile, 'linkedin_link', '') or '',
            },
            'privacy': {
                'is_private': getattr(profile, 'is_private', False),
                'who_can_follow': getattr(profile, 'who_can_follow', ''),
                'who_can_message': getattr(profile, 'who_can_message', ''),
                'who_can_mention': getattr(profile, 'who_can_mention', ''),
                'who_can_comment': getattr(profile, 'who_can_comment', ''),
                'show_activity': getattr(profile, 'show_activity', True),
            },
        },
        default=str,
        indent=2,
    ).lstrip()
    yield ',\n'

    yield '  "posts": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'id': post.pk,
            'body': post.body,
            'created_at': _iso(post.created_at),
            'edited_at': _iso(post.edited_at),
            'state': str(post.state),
            'visibility': str(post.visibility),
            'language': post.language,
            'like_count': post.like_count,
            'comment_count': post.comment_count,
            'repost_count': post.repost_count,
            'view_count': post.view_count,
            'shared_from_id': post.shared_from_id,
            'community': post.community.slug if post.community_id else None,
            'media': [
                {'name': image.image.name, 'alt_text': image.alt_text, 'order': image.order}
                for image in post.images.all()
            ],
        }
        for post in Post.objects.filter(user=user)
        .select_related('community')
        .prefetch_related('images')[:MAX_ROWS_PER_SECTION]
    )
    yield ',\n'

    yield '  "comments": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'id': comment.pk,
            'post_id': comment.post_id,
            'parent_id': comment.parent_id,
            'body': comment.body,
            'created_at': _iso(comment.created_at),
            'edited_at': _iso(comment.edited_at),
            'is_deleted': comment.is_deleted,
            'like_count': comment.like_count,
        }
        for comment in Comment.objects.filter(author=user)[:MAX_ROWS_PER_SECTION]
    )
    yield ',\n'

    yield '  "post_likes": \n'
    yield '    '
    yield from _chunked_formatted(
        {'post_id': post_id}
        for post_id in user.post_likes.values_list('pk', flat=True)[
            :MAX_ROWS_PER_SECTION
        ]
    )
    yield ',\n'

    yield '  "comment_likes": \n'
    yield '    '
    yield from _chunked_formatted(
        {'comment_id': comment_id}
        for comment_id in user.comment_likes.values_list('pk', flat=True)[
            :MAX_ROWS_PER_SECTION
        ]
    )
    yield ',\n'

    yield '  "poll_votes": \n'
    yield '    '
    yield from _chunked_formatted(
        {'poll_id': vote.poll_id, 'option_id': vote.option_id}
        for vote in PollVote.objects.filter(user=user).select_related('option')[
            :MAX_ROWS_PER_SECTION
        ]
    )
    yield ',\n'

    yield '  "polls_created": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'post_id': poll.post_id,
            'expires_at': _iso(poll.expires_at),
            'options': [
                {'text': option.text, 'votes': option.vote_count}
                for option in poll.options.all()
            ],
        }
        for poll in Poll.objects.filter(post__user=user).prefetch_related('options')[
            :MAX_ROWS_PER_SECTION
        ]
    )
    yield ',\n'

    yield '  "messages_sent": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'conversation_id': message.conversation_id,
            'body': message.body,
            'created_at': _iso(message.created_at),
            'is_deleted': message.is_deleted,
        }
        for message in Message.objects.filter(sender=user)[:MAX_ROWS_PER_SECTION]
    )
    yield ',\n'

    yield '  "messages_received": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'conversation_id': message.conversation_id,
            'from_id': message.sender_id,
            'created_at': _iso(message.created_at),
            'body': message.body,
        }
        for message in Message.objects.filter(
            conversation__memberships__user=user
        ).exclude(sender=user)[:MAX_ROWS_PER_SECTION]
    )
    yield ',\n'

    yield '  "social_graph": {\n'
    graph_sections = (
        ('following', Follow.objects.filter(follower=user), 'following'),
        ('followers', Follow.objects.filter(following=user), 'follower'),
        ('blocked', Block.objects.filter(blocker=user), 'blocked'),
        ('muted', Mute.objects.filter(muter=user), 'muted'),
        ('restricted', Restrict.objects.filter(restrictor=user), 'restricted'),
        ('close_friends', CloseFriend.objects.filter(owner=user), 'friend'),
    )
    for index, (label, queryset, field) in enumerate(graph_sections):
        if index:
            yield ',\n'
        yield '    "%s": ' % label
        yield from _chunked_formatted(
            getattr(edge, field).username for edge in queryset.select_related(field)
        )
    yield '\n  },\n'

    yield '  "follow_requests_sent": \n'
    yield '    '
    yield from _chunked_formatted(
        {'username': request.target.username, 'status': str(request.status)}
        for request in FollowRequest.objects.filter(requester=user).select_related(
            'target'
        )
    )
    yield ',\n'

    yield '  "communities": \n'
    yield '    '
    yield from _chunked_formatted(
        {'slug': member.community.slug, 'role': str(member.role)}
        for member in CommunityMember.objects.filter(user=user).select_related(
            'community'
        )
    )
    yield ',\n'

    yield '  "conversations": \n'
    yield '    '
    yield from _chunked_formatted(
        {'conversation_id': member.conversation_id, 'muted': member.is_muted}
        for member in ConversationMember.objects.filter(user=user)
    )
    yield ',\n'

    yield '  "notifications": \n'
    yield '    '
    yield from _chunked_formatted(
        {
            'verb': notification.verb,
            'actor': notification.actor.username if notification.actor else None,
            'message': notification.message,
            'created_at': _iso(notification.created_at),
            'is_read': notification.is_read,
        }
        for notification in Notification.objects.filter(recipient=user)[
            :MAX_ROWS_PER_SECTION
        ]
    )
    yield '\n'
    yield '}\n'


def delete_user_now(user):
    """Erase a user and everything they produced."""
    from django.contrib.auth.models import User

    from core.storage import delete_file
    from messaging.models import MessageAttachment
    from posts.models import Post, PostImage, PostVideo

    profile = getattr(user, 'profile', None)
    if profile is not None:
        for field_name in ('profile_image', 'cover_image'):
            media = getattr(profile, field_name)
            if media:
                delete_file(media.name)

    # User and post foreign-key cascades remove database rows but Django does
    # not remove their stored objects. Collect every user-owned media path
    # before deleting the account, including media attached to sent messages.
    media_names = list(
        PostImage.objects.filter(post__user=user).values_list('image', flat=True)
    )
    media_names.extend(
        PostVideo.objects.filter(post__user=user).values_list('video', flat=True)
    )
    media_names.extend(
        MessageAttachment.objects.filter(message__sender=user).values_list(
            'file', flat=True
        )
    )
    for name in media_names:
        delete_file(name)

    User.objects.filter(pk=user.pk).delete()


def process_due_deletions(now=None):
    """Run deletions whose grace period has passed. Called by cron."""
    from .models import DeletionRequest

    now = now or timezone.now()
    due = DeletionRequest.objects.filter(
        effective_at__lte=now, cancelled_at__isnull=True
    ).select_related('user')

    deleted = 0
    for request in due:
        delete_user_now(request.user)
        deleted += 1
    return deleted
