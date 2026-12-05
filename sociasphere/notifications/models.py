from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class Notification(models.Model):
    class Verb(models.TextChoices):
        LIKE = 'like', 'liked your post'
        COMMENT = 'comment', 'commented on your post'
        COMMENT_LIKE = 'comment_like', 'liked your comment'
        REPLY = 'reply', 'replied to your comment'
        FOLLOW = 'follow', 'followed you'
        FOLLOW_REQUEST = 'follow_request', 'asked to follow you'
        FOLLOW_ACCEPT = 'follow_accept', 'accepted your follow request'
        MENTION = 'mention', 'mentioned you'
        MESSAGE = 'message', 'sent you a message'
        SYSTEM = 'system', 'System notice'
        COMMENT_PENDING = 'comment_pending', 'comment waiting for approval'
        GROUP_INVITE = 'group_invite', 'added you to a group'
        MODERATION = 'moderation', 'moderation action on your account'

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='actions',
    )
    verb = models.CharField(max_length=24, choices=Verb.choices, db_index=True)
    target_content_type = models.ForeignKey(
        ContentType, null=True, blank=True, on_delete=models.CASCADE,
    )
    target_object_id = models.BigIntegerField(null=True, blank=True)
    target = GenericForeignKey('target_content_type', 'target_object_id')
    url = models.CharField(max_length=500, blank=True, default='')
    message = models.CharField(max_length=300, blank=True, default='')
    # Notifications sharing a group key collapse into one row with a counter,
    # which is what stops "X and 47 others liked your post" becoming 48 rows.
    group_key = models.CharField(max_length=200, blank=True, default='', db_index=True)
    group_count = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    is_read = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at']),
            models.Index(fields=['target_content_type', 'target_object_id']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['recipient', 'group_key'],
                condition=~models.Q(group_key=''),
                name='uniq_notification_group',
            ),
        ]

    def __str__(self):
        return '%s -> %s: %s' % (self.actor, self.recipient, self.verb)