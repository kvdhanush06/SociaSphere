import logging

from django.urls import reverse
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from .models import Conversation, ConversationMember, Message, MessageAttachment

log = logging.getLogger('sociasphere.messaging')

PRESENCE_TTL_SECONDS = 45
TYPING_DEBOUNCE_SECONDS = 2


def presence_key(user_id):
    return 'presence:user:%s' % user_id


def is_online(user_id):
    from django.core.cache import cache

    return cache.get(presence_key(user_id)) is not None


def add_presence(user_id):
    from django.core.cache import cache

    cache.set(presence_key(user_id), '1', PRESENCE_TTL_SECONDS)


def drop_presence(user_id):
    from django.core.cache import cache

    cache.delete(presence_key(user_id))


def membership(user, conversation):
    return ConversationMember.objects.filter(
        conversation=conversation, user=user
    ).first()


def is_member(user, conversation):
    return membership(user, conversation) is not None


def can_administer(user, conversation):
    """Only group owners and admins may add or remove people."""
    record = membership(user, conversation)
    return record is not None and record.can_administer


def blocked_by_other_party(conversation, sender):
    """True when anybody in this conversation blocks *sender*."""
    from graphs.models import Block

    return Block.objects.filter(
        blocked_id=sender.pk, blocker__memberships__conversation=conversation
    ).exists()


@transaction.atomic
def get_or_create_dm(user_a, user_b, request_sender=None):
    """The 1:1 conversation between two users, created on first use.

    Matched on the exact pair rather than "any conversation of mine with two
    members", which otherwise returns a group of three that also happens to
    contain both of us.
    """
    if user_a.pk == user_b.pk:
        raise ValueError('You cannot message yourself.')

    # A single membership join filtered on both users would require one row to
    # match two ids, which never happens, so the pair would never match and
    # every send would open another conversation. Two subqueries, one join.
    member_ids = ConversationMember.objects.filter(
        user_id__in=[user_a.pk, user_b.pk]
    ).values('conversation_id')

    conversation = (
        Conversation.objects.filter(
            kind=Conversation.Kind.DIRECT,
            memberships__user_id__in=[user_a.pk, user_b.pk],
        )
        .annotate(member_total=Count('memberships', distinct=True))
        .filter(member_total=2, id__in=member_ids)
        .order_by('id')
        .first()
    )
    if conversation is not None:
        if (
            request_sender is None
            and conversation.request_status == Conversation.RequestStatus.PENDING
        ):
            conversation.request_status = Conversation.RequestStatus.ACCEPTED
            conversation.request_sender = None
            conversation.save(
                update_fields=['request_status', 'request_sender', 'updated_at']
            )
        return conversation

    conversation = Conversation.objects.create(
        kind=Conversation.Kind.DIRECT,
        created_by=user_a,
        request_sender=request_sender,
        request_status=(
            Conversation.RequestStatus.PENDING
            if request_sender is not None
            else Conversation.RequestStatus.ACCEPTED
        ),
    )
    ConversationMember.objects.bulk_create(
        [
            ConversationMember(
                conversation=conversation,
                user=user,
                role=ConversationMember.Role.OWNER,
            )
            for user in (user_a, user_b)
        ]
    )
    return conversation


@transaction.atomic
def create_group(creator, members, title=''):
    conversation = Conversation.objects.create(
        kind=Conversation.Kind.GROUP,
        title=(title or '').strip()[:100],
        created_by=creator,
    )
    rows = [
        ConversationMember(
            conversation=conversation, user=creator, role=ConversationMember.Role.OWNER
        )
    ]
    for member in members:
        if member.pk == creator.pk:
            continue
        rows.append(
            ConversationMember(conversation=conversation, user=member)
        )
    ConversationMember.objects.bulk_create(rows)
    return conversation


def can_message(sender, recipient_profile):
    """Privacy and block rules for opening a DM."""
    if recipient_profile is None or sender.pk == recipient_profile.user_id:
        return False

    from graphs.models import Block

    if Block.blocks(sender.pk, recipient_profile.user_id):
        return False
    if recipient_profile.who_can_message == 'nobody':
        return False
    if recipient_profile.who_can_message == 'following':
        from graphs.models import Follow

        return Follow.objects.filter(
            follower=recipient_profile.user, following=sender
        ).exists() or Follow.objects.filter(
            follower=sender, following=recipient_profile.user
        ).exists()
    return True


def direct_participants_ok(conversation, sender):
    """Re-check the DM privacy rules on every send, not only when opening one.

    A conversation is not permanent permission: the recipient can turn messages
    off at any point, and a block has to take effect immediately.
    """
    if conversation.kind == Conversation.Kind.GROUP:
        return not blocked_by_other_party(conversation, sender)

    others = conversation.memberships.exclude(user=sender).select_related('user__profile')
    for other in others:
        if not can_message(sender, other.user.profile):
            return False
    return True


@transaction.atomic
def send_message(conversation, sender, body, reply_to=None, attachments=None):
    body = (body or '').strip()[:2000]
    if not body and not attachments:
        raise ValueError('A message needs text or an attachment.')

    if (
        conversation.kind == Conversation.Kind.DIRECT
        and conversation.request_status == Conversation.RequestStatus.DECLINED
    ):
        raise ValueError('This message request was declined.')

    if (
        conversation.kind == Conversation.Kind.DIRECT
        and conversation.request_status == Conversation.RequestStatus.PENDING
    ):
        if conversation.request_sender_id != sender.pk:
            raise ValueError('Accept this message request before replying.')
        if conversation.messages.exists():
            raise ValueError('Wait for the recipient to accept your message request.')

    message = Message.objects.create(
        conversation=conversation, sender=sender, body=body, reply_to=reply_to
    )
    for attachment in attachments or []:
        MessageAttachment.objects.create(message=message, **attachment)

    preview = body[:140] if body else 'Sent an attachment'
    Conversation.objects.filter(pk=conversation.pk).update(
        last_message_at=message.created_at,
        last_message_preview=preview,
        updated_at=message.created_at,
    )
    # Only the sender has read the message; nulling the others is what makes it
    # show up in their unread badge.
    ConversationMember.objects.filter(conversation=conversation).exclude(
        user=sender
    ).update(last_read_at=None)

    if conversation.request_status != Conversation.RequestStatus.PENDING:
        broadcast(
            conversation.id,
            {
                'kind': 'message.new',
                'conversation_id': conversation.id,
                'message': serialize_message(message),
            },
        )

    from notifications.services import notify

    for member in conversation.memberships.exclude(user=sender).select_related('user'):
        notify(
            recipient=member.user,
            actor=sender,
            verb='message',
            url=('/messages/c/%s/' % conversation.id),
            # Message bodies can appear in browser notifications on locked or
            # shared devices. Keep notification text generic by default.
            message=(
                'Message request'
                if conversation.request_status == Conversation.RequestStatus.PENDING
                else 'New message'
            ),
            dedupe_minutes=1,
        )
    return message


@transaction.atomic
def accept_message_request(recipient, conversation_id):
    conversation = (
        Conversation.objects.select_for_update()
        .filter(
            pk=conversation_id,
            kind=Conversation.Kind.DIRECT,
            request_status=Conversation.RequestStatus.PENDING,
        )
        .first()
    )
    if (
        conversation is None
        or conversation.request_sender_id == recipient.pk
        or not is_member(recipient, conversation)
        or conversation.request_sender_id is None
    ):
        return False

    from graphs.models import Block

    if Block.blocks(recipient.pk, conversation.request_sender_id):
        return False

    conversation.request_status = Conversation.RequestStatus.ACCEPTED
    conversation.save(update_fields=['request_status', 'updated_at'])
    return True


@transaction.atomic
def decline_message_request(recipient, conversation_id):
    conversation = (
        Conversation.objects.select_for_update()
        .filter(
            pk=conversation_id,
            kind=Conversation.Kind.DIRECT,
            request_status=Conversation.RequestStatus.PENDING,
        )
        .first()
    )
    if (
        conversation is None
        or conversation.request_sender_id == recipient.pk
        or not is_member(recipient, conversation)
        or conversation.request_sender_id is None
    ):
        return False

    conversation.request_status = Conversation.RequestStatus.DECLINED
    conversation.save(update_fields=['request_status', 'updated_at'])
    return True



def broadcast(conversation_id, payload):
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        channel_layer = get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            'conversation_%s' % conversation_id,
            {'type': 'chat.event', 'payload': payload},
        )
    except Exception:
        log.warning('chat broadcast failed for conversation %s', conversation_id)


def serialize_message(message):
    return {
        'id': message.id,
        'sender_id': message.sender_id,
        'sender': message.sender.username,
        'body': message.body,
        'created_at': message.created_at.isoformat(),
        'reply_to_id': message.reply_to_id,
        'attachments': [
            {
                'url': reverse('messaging:attachment', args=[item.pk]),
                'kind': item.kind,
                'name': item.name,
            }
            for item in message.attachments.all()
        ],
    }


def mark_read(user, conversation):
    ConversationMember.objects.filter(
        conversation=conversation, user=user
    ).update(last_read_at=timezone.now())


def evict_member(conversation, user):
    """Remove somebody and make sure their live sockets stop receiving.

    Deleting the membership row alone leaves an already-open socket in the
    channel layer group, which keeps delivering the conversation.
    """
    ConversationMember.objects.filter(
        conversation=conversation, user=user
    ).delete()

    from notifications.services import evict_socket

    evict_socket(user.pk)
    broadcast(
        conversation.pk,
        {
            'kind': 'members.changed',
            'conversation_id': conversation.pk,
            'removed': user.username,
        },
    )
    broadcast(
        conversation.pk,
        {'kind': 'presence', 'user': user.username, 'online': False},
    )


def touch_typing(user, conversation_id):
    """Server-side typing throttle.

    The browser debounces, but the browser is not something the server can
    rely on, and every typing frame fans out to every member.
    """
    from django.core.cache import cache

    key = 'typing:%s:%s' % (conversation_id, user.pk)
    if cache.get(key):
        return False
    cache.set(key, '1', TYPING_DEBOUNCE_SECONDS)
    return True
