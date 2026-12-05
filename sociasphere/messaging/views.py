from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Profile
from core.pagination import page as keyset_page
from core.ratelimit import rate_limit
from graphs.models import Block

from .models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
    MessageReaction,
)
from .services import (
    broadcast,
    can_administer,
    can_message,
    accept_message_request,
    create_group,
    decline_message_request,
    direct_participants_ok,
    evict_member,
    get_or_create_dm,
    is_member,
    is_online,
    mark_read,
    membership,
    send_message,
)

MAX_ATTACHMENTS_PER_MESSAGE = 3
THREAD_PAGE_SIZE = 40
IMAGE_SUFFIXES = ('png', 'jpg', 'jpeg', 'gif', 'webp')
GENERIC_FAILURE = 'That request could not be completed.'


def _validated_attachments(files):
    """Return ``(accepted, rejected_notes)``.

    Validation is by extension and by decoded content, never by the declared
    content type: that header is chosen by the sender, and an .html attachment
    served out of the media directory would run in this site's origin.
    """
    from core.upload_validation import validate_attachment

    accepted, rejected = [], []
    for upload in list(files)[:MAX_ATTACHMENTS_PER_MESSAGE]:
        try:
            name = validate_attachment(upload)
        except ValueError as exc:
            rejected.append(str(exc))
            continue
        suffix = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
        accepted.append(
            {
                'file': upload,
                'kind': 'image' if suffix in IMAGE_SUFFIXES else 'file',
                'name': name,
            }
        )
    return accepted, rejected


@login_required
def inbox(request):
    archived = request.GET.get('archived') == '1'
    memberships = (
        ConversationMember.objects.filter(user=request.user, is_archived=archived)
        .filter(
            Q(conversation__kind=Conversation.Kind.GROUP)
            | Q(conversation__request_status=Conversation.RequestStatus.ACCEPTED)
        )
        .select_related('conversation')
        .prefetch_related(
            'conversation__memberships__user__profile',
            'conversation__messages',
        )
    )

    rows = []
    for record in memberships:
        conversation = record.conversation
        others = [
            member.user
            for member in conversation.memberships.all()
            if member.user_id != request.user.pk
        ]
        cutoff = record.last_read_at or conversation.created_at
        unread = sum(
            1
            for message in conversation.messages.all()
            if message.created_at > cutoff
            and message.sender_id != request.user.pk
            and not message.is_deleted
        )
        rows.append(
            {
                'conversation': conversation,
                'other': others[0] if len(others) == 1 else None,
                'last_message': conversation.last_message_preview,
                'last_message_at': (
                    conversation.last_message_at or conversation.created_at
                ),
                'unread': unread,
                'muted': record.is_muted,
                'online': is_online(others[0].pk) if len(others) == 1 else False,
                'is_group': conversation.kind == Conversation.Kind.GROUP,
            }
        )

    rows.sort(key=lambda item: item['last_message_at'], reverse=True)
    request_count = Conversation.objects.filter(
        kind=Conversation.Kind.DIRECT,
        request_status=Conversation.RequestStatus.PENDING,
        memberships__user=request.user,
    ).exclude(request_sender=request.user).distinct().count()
    return render(
        request,
        'messaging/inbox.html',
        {
            'conversations': rows,
            'archived': archived,
            'request_count': request_count,
        },
    )


@login_required
def requests_inbox(request):
    conversations = (
        Conversation.objects.filter(
            kind=Conversation.Kind.DIRECT,
            request_status=Conversation.RequestStatus.PENDING,
            memberships__user=request.user,
        )
        .select_related('request_sender')
        .prefetch_related('memberships__user__profile', 'messages')
        .distinct()
    )

    received, sent = [], []
    for conversation in conversations:
        other = next(
            (
                membership.user
                for membership in conversation.memberships.all()
                if membership.user_id != request.user.pk
            ),
            None,
        )
        row = {'conversation': conversation, 'other': other}
        if conversation.request_sender_id == request.user.pk:
            sent.append(row)
        else:
            received.append(row)

    return render(
        request,
        'messaging/requests.html',
        {'requests': received, 'sent_requests': sent},
    )


@login_required
def thread(request, pk):
    conversation = get_object_or_404(Conversation, id=pk)
    record = membership(request.user, conversation)
    if record is None:
        raise PermissionDenied
    if conversation.request_status == Conversation.RequestStatus.DECLINED:
        raise Http404
    if (
        conversation.kind == Conversation.Kind.DIRECT
        and conversation.request_status == Conversation.RequestStatus.PENDING
        and conversation.request_sender_id != request.user.pk
    ):
        raise Http404

    is_pending_request = (
        conversation.kind == Conversation.Kind.DIRECT
        and conversation.request_status == Conversation.RequestStatus.PENDING
    )
    if not is_pending_request:
        mark_read(request.user, conversation)

    history = (
        conversation.messages.select_related('sender', 'sender__profile', 'reply_to')
        .prefetch_related('attachments', 'reactions__user')
        .order_by('-created_at', '-id')
    )
    newest_first, next_cursor, has_next = keyset_page(
        history, request.GET.get('cursor'), THREAD_PAGE_SIZE
    )
    # Oldest at the top of the thread, so the window reverses back to
    # chronological order for the template.
    window = list(reversed(newest_first))

    others = [
        member.user
        for member in conversation.memberships.select_related('user').all()
        if member.user_id != request.user.pk
    ]

    return render(
        request,
        'messaging/thread.html',
        {
            'conversation': conversation,
            'messages_qs': window,
            'other': others[0] if len(others) == 1 else None,
            'others': others,
            'other_online': (
                is_online(others[0].pk)
                if not is_pending_request and len(others) == 1
                else False
            ),
            'can_administer': record.can_administer,
            'is_group': conversation.kind == Conversation.Kind.GROUP,
            'is_pending_request': is_pending_request,
            'is_request_sender': conversation.request_sender_id == request.user.pk,
            'can_reply': (
                not is_pending_request
                or (
                    conversation.request_sender_id == request.user.pk
                    and not conversation.messages.exists()
                )
            ),
            'realtime_enabled': not is_pending_request,
            'next_cursor': next_cursor,
            'has_next': has_next,
        },
    )


@login_required
@require_POST
@rate_limit(30, 300, 'messaging:start')
def start_dm(request, pk):
    target = get_object_or_404(Profile.objects.select_related('user'), user_id=pk)

    if target.user_id == request.user.pk:
        messages.error(request, 'You cannot message yourself.')
        return redirect('messaging:inbox')
    if Block.blocks(request.user.pk, target.user_id):
        messages.error(request, 'You cannot message this user.')
        return redirect('messaging:inbox')
    if not can_message(request.user, target):
        messages.error(request, 'This user does not accept messages from you.')
        return redirect('messaging:inbox')

    from graphs.models import Follow

    mutually_connected = (
        Follow.objects.filter(follower=request.user, following=target.user).exists()
        and Follow.objects.filter(follower=target.user, following=request.user).exists()
    )
    conversation = get_or_create_dm(
        request.user,
        target.user,
        request_sender=None if mutually_connected else request.user,
    )
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
def accept_request(request, pk):
    if not accept_message_request(request.user, pk):
        raise Http404
    messages.success(request, 'Message request accepted.')
    return redirect('messaging:thread', pk=pk)


@login_required
@require_POST
def decline_request(request, pk):
    if not decline_message_request(request.user, pk):
        raise Http404
    messages.success(request, 'Message request declined.')
    return redirect('messaging:requests')


@login_required
def message_attachment(request, pk):
    attachment = get_object_or_404(
        MessageAttachment.objects.select_related('message__conversation'), pk=pk
    )
    conversation = attachment.message.conversation
    if not is_member(request.user, conversation):
        raise Http404
    if conversation.request_status == Conversation.RequestStatus.DECLINED:
        raise Http404
    if (
        conversation.kind == Conversation.Kind.DIRECT
        and conversation.request_status == Conversation.RequestStatus.PENDING
        and conversation.request_sender_id != request.user.pk
    ):
        raise Http404
    if conversation.kind == Conversation.Kind.DIRECT and not direct_participants_ok(
        conversation, request.user
    ):
        raise Http404

    try:
        attachment.file.open('rb')
    except (FileNotFoundError, OSError, ValueError):
        raise Http404
    filename = attachment.name or 'attachment'
    is_image = attachment.kind == MessageAttachment.Kind.IMAGE
    response = FileResponse(
        attachment.file,
        as_attachment=not is_image,
        filename=filename if not is_image else None,
        content_type='application/octet-stream' if not is_image else None,
    )
    response['X-Content-Type-Options'] = 'nosniff'
    response['Cache-Control'] = 'private, no-store'
    if is_image:
        response['Content-Disposition'] = 'inline; filename="image"'
    return response


@login_required
@require_POST
@rate_limit(40, 60, 'messaging:send')
def send(request, pk):
    conversation = get_object_or_404(Conversation, id=pk)
    if not is_member(request.user, conversation):
        raise PermissionDenied
    if not direct_participants_ok(conversation, request.user):
        messages.error(request, 'That conversation is no longer available.')
        return redirect('messaging:inbox')

    body = request.POST.get('body', '')
    reply_to = None
    reply_id = request.POST.get('reply_to')
    if reply_id:
        reply_to = Message.objects.filter(
            id=reply_id, conversation=conversation
        ).first()

    accepted, rejected = _validated_attachments(request.FILES.getlist('attachment'))
    for note in rejected:
        messages.error(request, note)

    try:
        send_message(
            conversation,
            request.user,
            body,
            reply_to=reply_to,
            attachments=accepted,
        )
    except ValueError as exc:
        messages.error(request, str(exc))

    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(10, 3600, 'messaging:create_group')
def create_group_view(request):
    title = (request.POST.get('title') or '').strip()[:100]
    raw = (request.POST.get('members') or '').replace(',', ' ').split()
    usernames = [
        name.strip().lstrip('@') for name in raw
    ][: Conversation.MAX_GROUP_SIZE]

    if not title:
        messages.error(request, 'Give the group a name.')
        return redirect('messaging:inbox')

    members = list(
        User.objects.filter(username__in=usernames).exclude(pk=request.user.pk)
    )
    if not members:
        messages.error(request, 'Add at least one existing username.')
        return redirect('messaging:inbox')

    conversation = create_group(request.user, members, title=title)

    from notifications.services import notify

    for member in members:
        notify(
            recipient=member,
            actor=request.user,
            verb='group_invite',
            target=conversation,
            url='/messages/c/%s/' % conversation.pk,
            message='%s added you to %s' % (request.user.username, title),
        )

    messages.success(request, 'Group created.')
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(30, 300, 'messaging:group_admin')
def group_add_member(request, pk):
    conversation = get_object_or_404(
        Conversation, id=pk, kind=Conversation.Kind.GROUP
    )
    if not can_administer(request.user, conversation):
        raise PermissionDenied


    username = (request.POST.get('username') or '').strip().lstrip('@')
    recipient = User.objects.filter(username__iexact=username).select_related(
        'profile'
    ).first()

    # One wording for every failure, so this endpoint cannot be used to work
    # out which usernames exist or who has messages switched off.
    if recipient is None or recipient.pk == request.user.pk:
        messages.error(request, GENERIC_FAILURE)
        return redirect('messaging:thread', pk=conversation.pk)
    if Block.blocks(request.user.pk, recipient.pk) or Block.blocks(
        recipient.pk, request.user.pk
    ):
        messages.error(request, GENERIC_FAILURE)
        return redirect('messaging:thread', pk=conversation.pk)
    if not can_message(request.user, recipient.profile):
        messages.error(
            request, '@%s does not accept messages from you.' % recipient.username
        )
        return redirect('messaging:thread', pk=conversation.pk)
    if conversation.memberships.count() >= Conversation.MAX_GROUP_SIZE:
        messages.error(request, 'That group is full.')
        return redirect('messaging:thread', pk=conversation.pk)

    _, created = ConversationMember.objects.get_or_create(
        conversation=conversation, user=recipient
    )
    if not created:
        messages.info(request, '@%s is already in this group.' % recipient.username)
        return redirect('messaging:thread', pk=conversation.pk)

    from notifications.services import notify

    notify(
        recipient=recipient,
        actor=request.user,
        verb='group_invite',
        target=conversation,
        url='/messages/c/%s/' % conversation.pk,
        message='%s added you to %s' % (request.user.username, conversation.title),
    )
    broadcast(
        conversation.pk, {'kind': 'members.changed', 'conversation_id': conversation.pk}
    )
    messages.success(request, '@%s added to the group.' % recipient.username)
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(30, 300, 'messaging:group_admin')
def group_remove_member(request, pk, user_id):
    conversation = get_object_or_404(
        Conversation, id=pk, kind=Conversation.Kind.GROUP
    )
    if not can_administer(request.user, conversation):
        raise PermissionDenied
    if user_id == request.user.pk:
        messages.error(request, 'Use the leave button to remove yourself.')
        return redirect('messaging:thread', pk=conversation.pk)

    target = (
        conversation.memberships.select_related('user').filter(user_id=user_id).first()
    )
    if target is None:
        return redirect('messaging:thread', pk=conversation.pk)

    evict_member(conversation, target.user)
    messages.success(request, '@%s removed from the group.' % target.user.username)
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(30, 300, 'messaging:group')
def group_leave(request, pk):
    conversation = get_object_or_404(
        Conversation, id=pk, kind=Conversation.Kind.GROUP
    )
    record = membership(request.user, conversation)
    if record is None:
        raise PermissionDenied

    record.delete()
    if not conversation.memberships.filter(
        role=ConversationMember.Role.OWNER
    ).exists():
        # Hand the role to whoever has been there longest, otherwise the group
        # is left with nobody able to administer it.
        heir = (
            conversation.memberships.select_related('user')
            .order_by('joined_at')
            .first()
        )
        if heir is not None:
            heir.role = ConversationMember.Role.OWNER
            heir.save(update_fields=['role'])

    messages.success(request, 'You left the group.')
    return redirect('messaging:inbox')


@login_required
@require_POST
@rate_limit(20, 300, 'messaging:rename')
def group_rename(request, pk):
    conversation = get_object_or_404(
        Conversation, id=pk, kind=Conversation.Kind.GROUP
    )
    if not can_administer(request.user, conversation):
        raise PermissionDenied

    title = (request.POST.get('title') or '').strip()[:100]
    if not title:
        messages.error(request, 'A group needs a name.')
        return redirect('messaging:thread', pk=conversation.pk)

    conversation.title = title
    conversation.save(update_fields=['title'])
    broadcast(
        conversation.pk,
        {
            'kind': 'conversation.renamed',
            'conversation_id': conversation.pk,
            'title': title,
        },
    )
    messages.success(request, 'Group renamed.')
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(60, 300, 'messaging:settings')
def set_membership_flag(request, pk, flag):
    conversation = get_object_or_404(Conversation, id=pk)
    record = membership(request.user, conversation)
    if record is None or flag not in ('is_muted', 'is_archived'):
        raise PermissionDenied

    setattr(record, flag, not getattr(record, flag))
    record.save(update_fields=[flag])
    cache.delete('unread-msgs:%s' % request.user.pk)

    if flag == 'is_archived':
        return redirect('messaging:inbox')
    return redirect('messaging:thread', pk=conversation.pk)


@login_required
@require_POST
@rate_limit(30, 300, 'messaging:delete')
def delete_message(request, pk):
    message = get_object_or_404(Message, id=pk)
    if message.sender_id != request.user.pk:
        raise PermissionDenied

    message.is_deleted = True
    message.save(update_fields=['is_deleted'])
    broadcast(
        message.conversation_id,
        {
            'kind': 'message.deleted',
            'conversation_id': message.conversation_id,
            'message_id': message.pk,
        },
    )
    messages.success(request, 'Message deleted.')
    return redirect('messaging:thread', pk=message.conversation_id)


@login_required
@require_POST
@rate_limit(60, 60, 'messaging:react')
def react(request, pk):
    message = get_object_or_404(Message, id=pk)
    if not is_member(request.user, message.conversation):
        raise PermissionDenied

    emoji = (request.POST.get('emoji') or '').strip()[:8]
    if not emoji:
        return redirect('messaging:thread', pk=message.conversation_id)

    existing = MessageReaction.objects.filter(
        message=message, user=request.user, emoji=emoji
    ).first()
    if existing:
        existing.delete()
    else:
        MessageReaction.objects.get_or_create(
            message=message, user=request.user, emoji=emoji
        )

    broadcast(
        message.conversation_id,
        {
            'kind': 'reaction',
            'conversation_id': message.conversation_id,
            'message_id': message.pk,
        },
    )
    return redirect('messaging:thread', pk=message.conversation_id)


@login_required
def search_messages(request):
    query = (request.GET.get('q') or '').strip()[:100]
    results = []
    if len(query) >= 2:
        results = (
            Message.objects.filter(
                conversation__memberships__user=request.user,
            )
            .filter(
                Q(conversation__kind=Conversation.Kind.GROUP)
                | Q(conversation__request_status=Conversation.RequestStatus.ACCEPTED)
            )
            .filter(
                is_deleted=False,
                body__icontains=query,
            )
            .select_related('sender', 'conversation')
            .order_by('-created_at')[:50]
        )
    return render(
        request, 'messaging/search.html', {'query': query, 'results': results}
    )
