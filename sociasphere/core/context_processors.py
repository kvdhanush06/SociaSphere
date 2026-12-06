from django.conf import settings

UNREAD_MESSAGE_CACHE_SECONDS = 30


def _unread_messages(user):
    """Unread messages across every conversation the user has not muted.

    Two queries regardless of how many conversations there are: one for the
    membership rows and one for the messages. The naive version ran a COUNT per
    conversation on every page render.
    """
    from messaging.models import ConversationMember, Message

    last_read_at_by_conversation = {
        row['conversation_id']: row['last_read_at']
        for row in ConversationMember.objects.filter(
            user=user, is_muted=False
        ).values('conversation_id', 'last_read_at')
    }
    if not last_read_at_by_conversation:
        return 0

    unread_count = 0
    rows = (
        Message.objects.filter(
            conversation_id__in=last_read_at_by_conversation,
            is_deleted=False,
        )
        .exclude(sender=user)
        .values_list('conversation_id', 'created_at')
    )
    for conversation_id, message_created_at in rows:
        last_read_at = last_read_at_by_conversation[conversation_id]
        if last_read_at is None or message_created_at > last_read_at:
            unread_count += 1
    return unread_count


def socia_globals(request):
    unread_notifications = 0
    unread_messages = 0
    user = getattr(request, 'user', None)

    if user is not None and user.is_authenticated:
        from django.core.cache import cache

        try:
            from notifications.services import unread_count

            unread_notifications = unread_count(user)
        except Exception:
            unread_notifications = 0

        try:
            key = 'unread-msgs:%s' % user.pk
            unread_messages = cache.get(key)
            if unread_messages is None:
                unread_messages = _unread_messages(user)
                cache.set(key, unread_messages, UNREAD_MESSAGE_CACHE_SECONDS)
        except Exception:
            unread_messages = 0

    return {
        'IS_HTMX': request.headers.get('HX-Request') == 'true',
        'SITE_URL': settings.SITE_URL,
        'SITE_NAME': settings.SITE_NAME,
        'unread_notifications': unread_notifications,
        'unread_messages': unread_messages,
        'GIF_SEARCH_ENABLED': bool(settings.TENOR_API_KEY),
        'SKILLS_CLOUD_BACKEND': bool(settings.SKILLS_CLOUD_BACKEND),
        'CSP_NONCE': getattr(request, 'csp_nonce', ''),
    }
