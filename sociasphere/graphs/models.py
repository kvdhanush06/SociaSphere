from django.conf import settings
from django.db import models
from django.db.models import Q


def blocks_either_way(user_a_id, user_b_id):
    return (
        Q(blocker_id=user_a_id, blocked_id=user_b_id)
        | Q(blocker_id=user_b_id, blocked_id=user_a_id)
    )


class Follow(models.Model):
    follower = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='following_edges',
    )
    following = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='follower_edges',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['follower', 'following'], name='uniq_follow_edge'),
            # A follow edge pointing back at yourself is always a bug, and the
            # unique constraint alone does not rule it out.
            models.CheckConstraint(
                condition=~Q(follower=models.F('following')),
                name='follow_not_self',
            ),
        ]
        indexes = [
            models.Index(fields=['follower', '-created_at']),
            models.Index(fields=['following', '-created_at']),
        ]

    def __str__(self):
        return '%s -> %s' % (self.follower, self.following)


class FollowRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        ACCEPTED = 'accepted', 'Accepted'
        DECLINED = 'declined', 'Declined'

    requester = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='follow_requests_sent',
    )
    target = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='follow_requests_received',
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['requester', 'target'], name='uniq_follow_request'),
            models.CheckConstraint(
                condition=~Q(requester=models.F('target')),
                name='follow_request_not_self',
            ),
        ]
        indexes = [models.Index(fields=['target', 'status'])]

    def __str__(self):
        return '%s -> %s (%s)' % (self.requester, self.target, self.status)


class Block(models.Model):
    blocker = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks',
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocked_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['blocker', 'blocked'], name='uniq_block'),
            models.CheckConstraint(
                condition=~Q(blocker=models.F('blocked')),
                name='block_not_self',
            ),
        ]
        indexes = [models.Index(fields=['blocker']), models.Index(fields=['blocked'])]

    def __str__(self):
        return '%s blocked %s' % (self.blocker, self.blocked)

    @classmethod
    def blocks(cls, user_a_id, user_b_id):
        """True when either user blocks the other."""
        return cls.objects.filter(blocks_either_way(user_a_id, user_b_id)).exists()

    @classmethod
    def hidden_author_ids(cls, viewer):
        """Ids of authors *viewer* must not see: blocked, blocked by, and muted."""
        blocked = cls.objects.filter(blocker=viewer).values_list('blocked_id', flat=True)
        blockers = cls.objects.filter(blocked=viewer).values_list('blocker_id', flat=True)
        muted = Mute.objects.filter(muter=viewer).values_list('muted_id', flat=True)
        return set(blocked) | set(blockers) | set(muted)


class Mute(models.Model):
    muter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mutes',
    )
    muted = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='muted_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['muter', 'muted'], name='uniq_mute'),
            models.CheckConstraint(
                condition=~Q(muter=models.F('muted')),
                name='mute_not_self',
            ),
        ]

    def __str__(self):
        return '%s muted %s' % (self.muter, self.muted)


class Restrict(models.Model):
    """A restricted user's comments arrive hidden, pending approval."""

    restrictor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='restricts',
    )
    restricted = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='restricted_by',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['restrictor', 'restricted'], name='uniq_restrict'),
            models.CheckConstraint(
                condition=~Q(restrictor=models.F('restricted')),
                name='restrict_not_self',
            ),
        ]

    def __str__(self):
        return '%s restricted %s' % (self.restrictor, self.restricted)


class CloseFriend(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='close_friends',
    )
    friend = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='close_friend_of',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['owner', 'friend'], name='uniq_close_friend'),
            models.CheckConstraint(
                condition=~Q(owner=models.F('friend')),
                name='close_friend_not_self',
            ),
        ]

    def __str__(self):
        return '%s close friends with %s' % (self.owner, self.friend)