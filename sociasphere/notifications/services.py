import datetime
import hashlib
import logging

from django.contrib.contenttypes.models import ContentType
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

log = logging.getLogger('sociasphere.notifications')

UNREAD_CACHE_SECONDS = 60
GROUP_WINDOW_MINUTES = 24 * 60

# Which profile switch turns each verb off. Verbs absent from the map have no
# preference and are always delivered.
PREFERENCE_FIELDS = {
    'comment': 'notify_comments',
    'reply': 'notify_comments',
    'comment_pending': 'notify_comments',
    'like': 'notify_likes',
    'comment_like': 'notify_likes',
    'mention': 'notify_mentions',
    'message': 'notify_messages',
}


def _resolve_target_url(url):
    """Accept either a ready URL or a (view name, kwargs) pair to reverse."""
    if not url:
        return ''
    if isinstance(url, (tuple, list)):
        name, kwargs = url
        try:
            return reverse(name, kwargs=kwargs)
        except NoReverseMatch:
            return ''
    return url


def unread_count(user):
    key = 'notif:unread:%s' % user.pk
    value = cache.get(key)
    if value is None:
        value = visible_notifications(user).filter(is_read=False).count()
        cache.set(key, value, UNREAD_CACHE_SECONDS)
    return value


def invalidate_badge(user_id):
    cache.delete('notif:unread:%s' % user_id)


def visible_notifications(user):
    from django.db.models import Q

    from graphs.models import Block
    from .models import Notification

    hidden_ids = Block.hidden_author_ids(user)
    return Notification.objects.filter(recipient=user).filter(
        Q(actor__isnull=True) | ~Q(actor_id__in=hidden_ids)
    )


def push_realtime(recipient_id, payload):
    """Best-effort socket push. A channel layer outage must not fail the write."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            'user:%s' % recipient_id,
            {'type': 'notification.new', 'payload': payload},
        )
    except Exception:
        log.warning('realtime notification push failed for user %s', recipient_id)


def _push_after_commit(recipient_id, payload):
    transaction.on_commit(
        lambda: push_realtime(recipient_id, payload)
    )


def evict_socket(user_id):
    """Drop every live socket for *user_id*, used when they are removed from a chat."""
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        channel_layer = get_channel_layer()
        if channel_layer is None:
            return

        async def disconnect():
            await channel_layer.group_send(
                'user:%s' % user_id,
                {'type': 'notification.disconnect'},
            )

        async_to_sync(disconnect)()
    except Exception:
        log.warning('could not evict sockets for user %s', user_id)


def _recipient_wants(user_id, verb):
    if user_id is None or verb == 'system':
        return True
    field = PREFERENCE_FIELDS.get(verb)
    if field is None:
        return True

    from accounts.models import Profile

    value = (
        Profile.objects.filter(user_id=user_id).values_list(field, flat=True).first()
    )
    return True if value is None else bool(value)


def group_key_for(verb, target, actor):
    digest = hashlib.sha1(
        ('%s|%s|%s' % (verb, getattr(target, 'pk', ''), getattr(actor, 'pk', ''))).encode()
    ).hexdigest()
    return digest[:40]


def _realtime_payload(notification, verb, actor):
    return {
        'id': notification.id,
        'verb': verb,
        'actor': actor.username if actor else None,
        'url': notification.url,
        'message': notification.message,
        'group_count': notification.group_count,
        'created_at': notification.created_at.isoformat(),
    }


def _increment_grouped_notification(notification):
    notification.group_count += 1
    notification.is_read = False
    notification.save(update_fields=['group_count', 'is_read'])
    invalidate_badge(notification.recipient_id)
    return notification


@transaction.atomic
def notify(
    recipient=None,
    recipient_id=None,
    actor=None,
    verb='system',
    target=None,
    url='',
    message='',
    dedupe_minutes=0,
    group=False,
):
    """Create a notification and push it over the recipient's socket.

    Never notifies somebody about their own action, respects the recipient's
    per-verb opt-outs, and can either suppress a repeat inside a time window or
    fold a run of similar events into one grouped row.
    """
    from .models import Notification

    recipient_pk = recipient.pk if recipient is not None else recipient_id
    if recipient_pk is None:
        return None
    if actor is not None and actor.pk == recipient_pk:
        return None
    if actor is not None:
        from graphs.models import Block

        if actor.pk in Block.hidden_author_ids(recipient or recipient_pk):
            return None
    if not _recipient_wants(recipient_pk, verb):
        return None

    content_type = ContentType.objects.get_for_model(target) if target is not None else None
    target_pk = getattr(target, 'pk', None)

    if dedupe_minutes:
        cutoff = timezone.now() - datetime.timedelta(minutes=dedupe_minutes)
        duplicate = Notification.objects.filter(
            recipient_id=recipient_pk,
            actor=actor,
            verb=verb,
            target_content_type=content_type,
            target_object_id=target_pk,
            created_at__gte=cutoff,
        ).exists()
        if duplicate:
            return None

    resolved_url = _resolve_target_url(url)

    group_key = ''
    if group:
        group_key = group_key_for(verb, target, actor)
        cutoff = timezone.now() - datetime.timedelta(minutes=GROUP_WINDOW_MINUTES)
        existing = (
            Notification.objects.select_for_update()
            .filter(recipient_id=recipient_pk, group_key=group_key, created_at__gte=cutoff)
            .first()
        )
        if existing is not None:
            _increment_grouped_notification(existing)
            _push_after_commit(
                recipient_pk, _realtime_payload(existing, verb, actor)
            )
            return existing

    try:
        notification = Notification.objects.create(
            recipient_id=recipient_pk,
            actor=actor,
            verb=verb,
            target_content_type=content_type,
            target_object_id=target_pk,
            url=resolved_url,
            message=message or '',
            group_key=group_key,
        )
    except IntegrityError:
        # The unique constraint caught a grouped row that fell outside the
        # window. Fold into it rather than dropping the event.
        existing = Notification.objects.filter(
            recipient_id=recipient_pk, group_key=group_key
        ).first()
        if existing is None:
            return None
        return _increment_grouped_notification(existing)

    invalidate_badge(notification.recipient_id)
    _push_after_commit(
        notification.recipient_id, _realtime_payload(notification, verb, actor)
    )
    return notification
