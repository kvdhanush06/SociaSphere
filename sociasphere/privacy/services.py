import json
import logging

from django.utils import timezone

EXPORT_VERSION = 3
EXPORT_CHUNK_SIZE = 500
logger = logging.getLogger(__name__)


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
    from communities.models import (
        CommunityEvent,
        CommunityBan,
        CommunityInvite,
        CommunityJoinRequest,
        CommunityMember,
        CommunityModAction,
        CommunityResource,
    )
    from graphs.models import Block, CloseFriend, Follow, FollowRequest, Mute, Restrict
    from messaging.models import ConversationMember, Message, MessageReaction
    from moderation.models import ModerationAppeal, Report, UserBan, UserWarning
    from notifications.models import Notification
    from posts.models import (
        Comment,
        CommentLike,
        Poll,
        PollVote,
        Post,
        PostEditHistory,
        PostView,
    )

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
            'theme': getattr(profile, 'theme', ''),
            'is_verified': getattr(profile, 'is_verified', False),
            'skills_sync_status': getattr(profile, 'skills_sync_status', ''),
            'skills_synced_at': _iso_timestamp(
                getattr(profile, 'skills_synced_at', None)
            ),
            'featured_post_ids': (
                list(profile.featured_posts.values_list('id', flat=True))
                if profile else []
            ),
            'pinned_post_id': getattr(profile, 'pinned_post_id', None),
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

    yield '  "post_edit_history": \n'
    yield '    '
    yield from format_rows(
        {
            'post_id': revision.post_id,
            'body': revision.body,
            'edited_at': _iso_timestamp(revision.edited_at),
        }
        for revision in PostEditHistory.objects.filter(post__user=user).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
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

    yield '  "post_views": \n'
    yield '    '
    yield from format_rows(
        {
            'post_id': view.post_id,
            'viewed_at': _iso_timestamp(view.viewed_at),
        }
        for view in PostView.objects.filter(viewer=user).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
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
        ('blocking_you', Block.objects.filter(blocked=user), 'blocker'),
        ('muted', Mute.objects.filter(muter=user), 'muted'),
        ('muted_you', Mute.objects.filter(muted=user), 'muter'),
        ('restricted', Restrict.objects.filter(restrictor=user), 'restricted'),
        ('restricting_you', Restrict.objects.filter(restricted=user), 'restrictor'),
        ('close_friends', CloseFriend.objects.filter(owner=user), 'friend'),
        ('added_you_as_close_friend', CloseFriend.objects.filter(friend=user), 'owner'),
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

    yield '  "communities_created": \n'
    yield '    '
    from communities.models import Community

    yield from format_rows(
        {
            'slug': community.slug,
            'name': community.name,
            'description': community.description,
            'visibility': str(community.visibility),
            'created_at': _iso_timestamp(community.created_at),
        }
        for community in Community.objects.filter(created_by=user).iterator(
            chunk_size=EXPORT_CHUNK_SIZE
        )
    )
    yield ',\n'

    yield '  "community_invites_sent": \n'
    yield '    '
    yield from format_rows(
        {
            'community': invite.community.slug,
            'invitee': invite.invitee.username,
            'accepted': invite.accepted,
            'created_at': _iso_timestamp(invite.created_at),
        }
        for invite in CommunityInvite.objects.filter(inviter=user).select_related(
            'community', 'invitee'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_invites_received": \n'
    yield '    '
    yield from format_rows(
        {
            'community': invite.community.slug,
            'inviter': invite.inviter.username if invite.inviter else None,
            'accepted': invite.accepted,
            'created_at': _iso_timestamp(invite.created_at),
        }
        for invite in CommunityInvite.objects.filter(invitee=user).select_related(
            'community', 'inviter'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_join_requests": \n'
    yield '    '
    yield from format_rows(
        {
            'community': join_request.community.slug,
            'created_at': _iso_timestamp(join_request.created_at),
        }
        for join_request in CommunityJoinRequest.objects.filter(user=user).select_related(
            'community'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_bans_received": \n'
    yield '    '
    yield from format_rows(
        {
            'community': ban.community.slug,
            'reason': ban.reason,
            'created_by': ban.created_by.username if ban.created_by else None,
            'created_at': _iso_timestamp(ban.created_at),
        }
        for ban in CommunityBan.objects.filter(user=user).select_related(
            'community', 'created_by'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_events_created": \n'
    yield '    '
    yield from format_rows(
        {
            'community': event.community.slug,
            'title': event.title,
            'description': event.description,
            'starts_at': _iso_timestamp(event.starts_at),
            'ends_at': _iso_timestamp(event.ends_at),
            'created_at': _iso_timestamp(event.created_at),
        }
        for event in CommunityEvent.objects.filter(created_by=user).select_related(
            'community'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_resources_added": \n'
    yield '    '
    yield from format_rows(
        {
            'community': resource.community.slug,
            'title': resource.title,
            'url': resource.url,
            'note': resource.note,
            'created_at': _iso_timestamp(resource.created_at),
        }
        for resource in CommunityResource.objects.filter(added_by=user).select_related(
            'community'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "community_moderation_actions": \n'
    yield '    '
    yield from format_rows(
        {
            'community': action.community.slug,
            'kind': str(action.kind),
            'target_id': action.target_id,
            'detail': action.detail,
            'created_at': _iso_timestamp(action.created_at),
        }
        for action in CommunityModAction.objects.filter(moderator=user).select_related(
            'community'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "reports_filed": \n'
    yield '    '
    yield from format_rows(
        {
            'target_type': report.target_content_type.model,
            'target_id': report.target_object_id,
            'reason': str(report.reason),
            'details': report.details,
            'status': str(report.status),
            'created_at': _iso_timestamp(report.created_at),
            'updated_at': _iso_timestamp(report.updated_at),
        }
        for report in Report.objects.filter(reporter=user).select_related(
            'target_content_type'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "moderation_appeals": \n'
    yield '    '
    yield from format_rows(
        {
            'action': str(appeal.action.action),
            'statement': appeal.statement,
            'status': str(appeal.status),
            'resolution_reason': appeal.resolution_reason,
            'created_at': _iso_timestamp(appeal.created_at),
            'updated_at': _iso_timestamp(appeal.updated_at),
        }
        for appeal in ModerationAppeal.objects.filter(user=user).select_related(
            'action'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "moderation_warnings": \n'
    yield '    '
    yield from format_rows(
        {
            'reason': warning.reason,
            'moderator': warning.moderator.username if warning.moderator else None,
            'created_at': _iso_timestamp(warning.created_at),
        }
        for warning in UserWarning.objects.filter(user=user).select_related(
            'moderator'
        ).iterator(chunk_size=EXPORT_CHUNK_SIZE)
    )
    yield ',\n'

    yield '  "account_bans": \n'
    yield '    '
    ban = UserBan.objects.filter(user=user).select_related('moderator').first()
    yield from format_rows(
        [
            {
                'reason': ban.reason,
                'moderator': ban.moderator.username if ban.moderator else None,
                'created_at': _iso_timestamp(ban.created_at),
                'lifted_at': _iso_timestamp(ban.lifted_at),
            }
        ] if ban else []
    )
    yield ',\n'

    yield '  "account_deletion_request": \n'
    yield '    '
    from .models import DeletionRequest

    deletion_request = DeletionRequest.objects.filter(user=user).first()
    yield json.dumps(
        {
            'requested_at': _iso_timestamp(deletion_request.requested_at),
            'effective_at': _iso_timestamp(deletion_request.effective_at),
            'cancelled_at': _iso_timestamp(deletion_request.cancelled_at),
        } if deletion_request else None,
        default=str,
        indent=2,
    ).lstrip()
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
    from django.core.cache import cache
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

    for key in (
        'interests:%s' % user.pk,
        'notif:unread:%s' % user.pk,
        'unread-msgs:%s' % user.pk,
        'presence:user:%s' % user.pk,
    ):
        cache.delete(key)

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
        try:
            delete_user_now(request.user)
        except Exception:
            logger.exception(
                'Account deletion failed for request %s; it will be retried',
                request.pk,
            )
        else:
            deleted += 1
    return deleted
