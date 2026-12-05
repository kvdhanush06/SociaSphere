from django.conf import settings
from django.db import models

from core.upload_validation import validate_image_upload


class Community(models.Model):
    class Visibility(models.TextChoices):
        PUBLIC = 'public', 'Public'
        PRIVATE = 'private', 'Private'

    slug = models.SlugField(max_length=60, unique=True, db_index=True)
    name = models.CharField(max_length=100)
    description = models.TextField(max_length=2000, blank=True, default='')
    avatar = models.ImageField(
        null=True, blank=True, upload_to='community_avatars/',
        validators=[validate_image_upload],
    )
    cover_image = models.ImageField(
        null=True, blank=True, upload_to='community_covers/',
        validators=[validate_image_upload],
    )
    visibility = models.CharField(
        max_length=10, choices=Visibility.choices, default=Visibility.PUBLIC,
        db_index=True,
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='communities_created',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    member_count = models.PositiveIntegerField(default=0)
    post_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-member_count', 'name']

    def __str__(self):
        return self.name

    @property
    def is_public(self):
        return self.visibility == self.Visibility.PUBLIC


class CommunityMember(models.Model):
    class Role(models.TextChoices):
        OWNER = 'owner', 'Owner'
        MODERATOR = 'moderator', 'Moderator'
        MEMBER = 'member', 'Member'

    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='memberships'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='community_memberships',
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['community', 'user'], name='uniq_community_member'
            ),
        ]
        indexes = [models.Index(fields=['user', '-joined_at'])]

    def __str__(self):
        return '%s in %s (%s)' % (self.user, self.community, self.role)


class CommunityBan(models.Model):
    """Stops somebody rejoining a community a moderator removed them from."""

    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='bans'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='community_bans',
    )
    reason = models.CharField(max_length=300, blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='community_bans_issued',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['community', 'user'], name='uniq_community_ban'
            ),
        ]


class CommunityRule(models.Model):
    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='rules'
    )
    ordinal = models.PositiveSmallIntegerField(default=1)
    text = models.CharField(max_length=300)

    class Meta:
        ordering = ['ordinal']


class CommunityEvent(models.Model):
    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='events'
    )
    title = models.CharField(max_length=200)
    description = models.TextField(max_length=2000, blank=True, default='')
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['starts_at']


class CommunityResource(models.Model):
    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='resources'
    )
    title = models.CharField(max_length=200)
    url = models.URLField(max_length=500)
    note = models.CharField(max_length=300, blank=True, default='')
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class CommunityInvite(models.Model):
    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='invites'
    )
    inviter = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='community_invites_sent',
    )
    invitee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='community_invites_received',
    )
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['community', 'invitee'], name='uniq_community_invite'
            ),
        ]


class CommunityJoinRequest(models.Model):
    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='join_requests'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='community_join_requests',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['community', 'user'], name='uniq_community_join_request'
            ),
        ]
        ordering = ['created_at']

    def __str__(self):
        return '%s -> %s' % (self.user, self.community)


class CommunityModAction(models.Model):
    """Audit trail for community-level moderation."""

    class Kind(models.TextChoices):
        REMOVE_POST = 'remove_post', 'Removed a post'
        REMOVE_COMMENT = 'remove_comment', 'Removed a comment'
        KICK = 'kick', 'Removed a member'
        BAN = 'ban', 'Banned a member'
        ROLE = 'role', 'Changed a role'

    community = models.ForeignKey(
        Community, on_delete=models.CASCADE, related_name='mod_actions'
    )
    moderator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name='community_mod_actions',
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='community_actions_received',
    )
    target_id = models.BigIntegerField(null=True, blank=True)
    detail = models.CharField(max_length=300, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']