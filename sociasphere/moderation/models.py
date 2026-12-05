from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models


class Report(models.Model):
    class Reason(models.TextChoices):
        SPAM = 'spam', 'Spam'
        ABUSE = 'abuse', 'Abuse or harassment'
        HATE = 'hate', 'Hateful content'
        MISINFO = 'misinformation', 'Misinformation'
        NSFW = 'nsfw', 'Not safe for work'
        SELF_HARM = 'self_harm', 'Self harm or suicide'
        OTHER = 'other', 'Something else'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        REVIEWED = 'reviewed', 'Reviewed'
        ACTIONED = 'actioned', 'Actioned'
        DISMISSED = 'dismissed', 'Dismissed'

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='reports_filed',
    )
    target_content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    target_object_id = models.BigIntegerField(db_index=True)
    target = GenericForeignKey('target_content_type', 'target_object_id')
    reason = models.CharField(max_length=20, choices=Reason.choices)
    details = models.CharField(max_length=1000, blank=True, default='')
    status = models.CharField(
        max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True,
    )
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='reports_handled',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', '-created_at'])]

    def __str__(self):
        return '%s report #%s (%s)' % (self.reason, self.pk, self.status)


class ModAction(models.Model):
    class Action(models.TextChoices):
        REMOVE_POST = 'remove_post', 'Removed post'
        RESTORE_POST = 'restore_post', 'Restored post'
        REMOVE_COMMENT = 'remove_comment', 'Removed comment'
        RESTORE_COMMENT = 'restore_comment', 'Restored comment'
        WARN_USER = 'warn_user', 'Warned user'
        SUSPEND_USER = 'suspend_user', 'Suspended user'
        UNSUSPEND_USER = 'unsuspend_user', 'Lifted suspension'
        BAN_USER = 'ban_user', 'Banned user'
        UNBAN_USER = 'unban_user', 'Lifted ban'
        DISMISS_REPORT = 'dismiss_report', 'Dismissed report'
        VERIFY_USER = 'verify_user', 'Verified user'
        UNVERIFY_USER = 'unverify_user', 'Removed verification'

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='mod_actions',
    )
    action = models.CharField(max_length=24, choices=Action.choices, db_index=True)
    target_content_type = models.ForeignKey(
        ContentType, null=True, on_delete=models.SET_NULL,
    )
    target_object_id = models.BigIntegerField(null=True)
    reason = models.CharField(max_length=500, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return '%s by %s' % (self.action, self.actor)


class ModerationAppeal(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Awaiting review'
        UPHELD = 'upheld', 'Decision upheld'
        REVERSED = 'reversed', 'Decision reversed'

    action = models.OneToOneField(
        ModAction, on_delete=models.CASCADE, related_name='appeal'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='moderation_appeals',
    )
    statement = models.CharField(max_length=1000)
    status = models.CharField(
        max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='moderation_appeals_reviewed',
    )
    resolution_reason = models.CharField(max_length=1000, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return 'Appeal #%s (%s)' % (self.pk, self.status)


class UserBan(models.Model):
    """Permanent exclusion, separate from a timed suspension."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ban_record'
    )
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='bans_issued',
    )
    reason = models.CharField(max_length=500, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    lifted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    @property
    def is_active(self):
        return self.lifted_at is None


class UserWarning(models.Model):
    """A recorded warning. Three of these and a moderator usually bans."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='warnings'
    )
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='warnings_issued',
    )
    reason = models.CharField(max_length=500, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
