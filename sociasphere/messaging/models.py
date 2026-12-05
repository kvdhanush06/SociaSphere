from django.conf import settings
from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    class Kind(models.TextChoices):
        DIRECT = 'direct', 'Direct message'
        GROUP = 'group', 'Group'

    class RequestStatus(models.TextChoices):
        PENDING = 'pending', 'Pending request'
        ACCEPTED = 'accepted', 'Accepted conversation'
        DECLINED = 'declined', 'Declined request'

    MAX_GROUP_SIZE = 50

    kind = models.CharField(
        max_length=10, choices=Kind.choices, default=Kind.DIRECT, db_index=True
    )
    title = models.CharField(max_length=100, blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='conversations_created',
    )
    request_sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='message_requests_sent',
    )
    request_status = models.CharField(
        max_length=10,
        choices=RequestStatus.choices,
        default=RequestStatus.ACCEPTED,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)
    # Denormalised so the inbox does not need a subquery per conversation.
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_message_preview = models.CharField(max_length=140, blank=True, default='')

    class Meta:
        ordering = ['-last_message_at', '-updated_at']

    def __str__(self):
        if self.kind == self.Kind.GROUP:
            return self.title or 'Group %s' % self.pk
        return 'DM %s' % self.pk


class ConversationMember(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name='memberships',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='conversations',
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    last_read_at = models.DateTimeField(null=True, blank=True)
    is_muted = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    joined_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['conversation', 'user'], name='uniq_conversation_member'
            ),
        ]
        indexes = [models.Index(fields=['user', '-last_read_at'])]

    @property
    def can_administer(self):
        return self.role in (self.Role.OWNER, self.Role.ADMIN)


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name='messages',
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='messages_sent',
    )
    body = models.TextField(max_length=2000, blank=True, default='')
    reply_to = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='replies',
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['conversation', 'created_at']),
            models.Index(fields=['conversation', '-created_at']),
        ]

    def __str__(self):
        return '%s in %s: %s' % (self.sender, self.conversation_id, self.body[:30])


class MessageAttachment(models.Model):
    class Kind(models.TextChoices):
        IMAGE = 'image', 'Image'
        FILE = 'file', 'File'

    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name='attachments',
    )
    file = models.FileField(upload_to='message_files/%Y/%m/')
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.FILE)
    name = models.CharField(max_length=200, blank=True, default='')

    def __str__(self):
        return self.name or self.file.name


class MessageReaction(models.Model):
    message = models.ForeignKey(
        Message, on_delete=models.CASCADE, related_name='reactions',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='message_reactions',
    )
    emoji = models.CharField(max_length=8)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['message', 'user', 'emoji'], name='uniq_message_reaction'
            ),
        ]
