import json

from django.utils import timezone

EXPORT_VERSION = 2
EXPORT_CHUNK_SIZE = 500


def _iso_timestamp(value):
    return value.isoformat() if value else None


def _chunked_formatted(rows, row_count):
    """Yield JSON array with indentation for readable streaming output."""
    yield '['
    for index, row in enumerate(rows):
        row_count[0] += 1
        if index:
            yield ',\n'
        yield '      '
        yield json.dumps(row, default=str, indent=2).lstrip()
    yield '\n    ]'


def _export_video(post):
    video = getattr(post, 'video', None)
    return {'name': video.video.name} if video and video.video else None


def user_export_data(user, row_count=None):
    """Yield the user's data as one JSON document.

    ``row_count`` counts records in collection sections, excluding nested
    fields and the account object. It is updated as each collection row is
    emitted, so a completed stream has an accurate count.
    """
    from communities.models import CommunityMember
    from graphs.models import Block, CloseFriend, Follow, FollowRequest, Mute, Restrict
    from messaging.models import ConversationMember, Message, MessageReaction
    from notifications.models import Notification
    from posts.models import Comment, CommentLike, Poll, PollVote, Post

    row_count = row_count if row_count is not None else [0]

    def format_rows(rows):
        return _chunked_formatted(rows, row_count)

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
            'date_joined': _iso_timestamp(user.date_joined),
            'last_login': _iso_timestamp(user.last_login),
            'bio': getattr(profile, 'profile_bio', '') or '',
            'location': getattr(profile, 'location', '') or '',
            'skills': getattr(profile, 'skills', '') or '',
            'profile_media': {
                'avatar': getattr(getattr(profile, 'profile_image', None), 'name', None)
                or None,
                'cover': getattr(getattr(profile, 'cover_image', None), 'name', None)
                or None,
            },
            'featured_post_ids': (
                list(profile.featured_posts.values_list('id', flat=True))
                if profile else []
            ),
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
            'notification_preferences': {
                'comments': getattr(profile, 'notify_comments', True),
                'likes': getattr(profile, 'notify_likes', True),
                'mentions': getattr(profile, 'notify_mentions', True),
                'messages': getattr(profile, 'notify_messages', True),
            },
        },
        default=str,
        indent=2,
    ).lstrip()
    yield ',\n'

    yield '  "posts": \n'
    yield '    '
    yield from format_rows(
        {
            'id': post.pk,
            'body': post.body,
            'created_at': _iso_timestamp(post.created_at),
            'scheduled_at': _iso_timestamp(post.scheduled_at),
            'edited_at': _iso_timestamp(post.edited_at),
            'state': str(post.state),
            'visibility': str(post.visibility),
            'language': post.language,
            'gif_url': post.gif_url,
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
            'video': _export_video(post),
        }
        for post in Post.objects.filter(user=user)
        .select_related('community', 'video')
        .prefetch_related('images').iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "comments": \n'
    yield '    '
    yield from format_rows(
        {
            'id': comment.pk,
            'post_id': comment.post_id,
            'parent_id': comment.parent_id,
            'body': comment.body,
            'created_at': _iso_timestamp(comment.created_at),
            'edited_at': _iso_timestamp(comment.edited_at),
            'is_deleted': comment.is_deleted,
            'like_count': comment.like_count,
        }
        for comment in Comment.objects.filter(author=user).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "post_likes": \n'
    yield '    '
    yield from format_rows(
        {'post_id': post_id}
        for post_id in user.post_likes.values_list('pk', flat=True).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "comment_likes": \n'
    yield '    '
    yield from format_rows(
        {'comment_id': comment_id}
        for comment_id in user.comment_likes.values_list('pk', flat=True).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "poll_votes": \n'
    yield '    '
    yield from format_rows(
        {'poll_id': vote.poll_id, 'option_id': vote.option_id}
        for vote in PollVote.objects.filter(user=user).select_related('option').iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "polls_created": \n'
    yield '    '
    yield from format_rows(
        {
            'post_id': poll.post_id,
            'expires_at': _iso_timestamp(poll.expires_at),
            'options': [
                {'text': option.text, 'votes': option.vote_count}
                for option in poll.options.all()
            ],
        }
        for poll in Poll.objects.filter(post__user=user).prefetch_related(
            'options'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "messages_sent": \n'
    yield '    '
    yield from format_rows(
        {
            'conversation_id': message.conversation_id,
            'body': message.body,
            'created_at': _iso_timestamp(message.created_at),
            'is_deleted': message.is_deleted,
            'attachments': [
                {
                    'name': attachment.name,
                    'kind': str(attachment.kind),
                    'file': attachment.file.name,
                }
                for attachment in message.attachments.all()
            ],
        }
        for message in Message.objects.filter(sender=user)
        .prefetch_related('attachments').iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "messages_received": \n'
    yield '    '
    yield from format_rows(
        {
            'conversation_id': message.conversation_id,
            'from_id': message.sender_id,
            'created_at': _iso_timestamp(message.created_at),
            'body': message.body,
            'attachments': [
                {
                    'name': attachment.name,
                    'kind': str(attachment.kind),
                    'file': attachment.file.name,
                }
                for attachment in message.attachments.all()
            ],
        }
        for message in Message.objects.filter(
            conversation__memberships__user=user
        ).exclude(sender=user).prefetch_related('attachments').iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "message_reactions": \n'
    yield '    '
    yield from format_rows(
        {
            'message_id': reaction.message_id,
            'conversation_id': reaction.message.conversation_id,
            'emoji': reaction.emoji,
            'created_at': _iso_timestamp(reaction.created_at),
        }
        for reaction in MessageReaction.objects.filter(user=user).select_related(
            'message'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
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
        yield from format_rows(
            getattr(edge, field).username
            for edge in queryset.select_related(field).iterator(
                chunk_size=EXPORT_CHUNK_SIZE
            )
        )
    yield '\n  },\n'

    yield '  "follow_requests_sent": \n'
    yield '    '
    yield from format_rows(
        {
            'username': follow_request.target.username,
            'status': str(follow_request.status),
        }
        for follow_request in FollowRequest.objects.filter(requester=user).select_related(
            'target'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "follow_requests_received": \n'
    yield '    '
    yield from format_rows(
        {
            'username': follow_request.requester.username,
            'status': str(follow_request.status),
            'created_at': _iso_timestamp(follow_request.created_at),
        }
        for follow_request in FollowRequest.objects.filter(target=user).select_related(
            'requester'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "communities": \n'
    yield '    '
    yield from format_rows(
        {'slug': member.community.slug, 'role': str(member.role)}
        for member in CommunityMember.objects.filter(user=user).select_related(
            'community'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "conversations": \n'
    yield '    '
    yield from format_rows(
        {
            'conversation_id': member.conversation_id,
            'role': str(member.role),
            'muted': member.is_muted,
            'archived': member.is_archived,
            'last_read_at': _iso_timestamp(member.last_read_at),
            'request_status': str(member.conversation.request_status),
            'request_sender_id': member.conversation.request_sender_id,
        }
        for member in ConversationMember.objects.filter(user=user).select_related(
            'conversation'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "notifications": \n'
    yield '    '
    yield from format_rows(
        {
            'verb': notification.verb,
            'actor': notification.actor.username if notification.actor else None,
            'message': notification.message,
            'created_at': _iso_timestamp(notification.created_at),
            'is_read': notification.is_read,
        }
        for notification in Notification.objects.filter(recipient=user)
        .select_related('actor').iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield '\n'
    yield '}\n'


def stream_user_export(user, export_request):
    """Mark an export complete only after every JSON chunk was consumed."""
    row_count = [0]
    yield from user_export_data(user, row_count)
    from .models import DataExportRequest

    DataExportRequest.objects.filter(pk=export_request.pk).update(
        completed_at=timezone.now(), row_count=row_count[0]
    )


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
