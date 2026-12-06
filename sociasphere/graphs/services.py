from django.db import transaction
from django.utils import timezone

from .models import Block, CloseFriend, Follow, FollowRequest, Mute, Restrict


def recount(user):
    from accounts.models import Profile

    Profile.objects.filter(user=user).update(
        following_count=Follow.objects.filter(follower=user).count(),
        follower_count=Follow.objects.filter(following=user).count(),
    )


def hidden_author_ids(user):
    """Ids of authors *user* must not see: blocked, blocked by, or muted."""
    blocked = Block.objects.filter(blocker=user).values_list('blocked_id', flat=True)
    blockers = Block.objects.filter(blocked=user).values_list('blocker_id', flat=True)
    muted = Mute.objects.filter(muter=user).values_list('muted_id', flat=True)
    return set(blocked) | set(blockers) | set(muted)


def visible_authors_filter(user):
    """Q object excluding authors that *user* blocked, was blocked by, or muted."""
    from django.db.models import Q

    hidden = hidden_author_ids(user)
    return ~Q(user_id__in=hidden) & (
        Q(shared_from__isnull=True) | ~Q(shared_from__user_id__in=hidden)
    )


@transaction.atomic
def follow(actor, target_user):
    """Follow *target_user*, honouring privacy and block rules.

    Returns one of: 'following', 'requested', 'self', 'blocked', 'exists'.
    """
    from accounts.models import Profile

    if actor.id == target_user.id:
        return 'self'
    if Block.blocks(actor.id, target_user.id):
        return 'blocked'

    target_profile = Profile.objects.get(user=target_user)
    if target_profile.who_can_follow == Profile.FollowPolicy.NOBODY:
        return 'exists'

    if Follow.objects.filter(follower=actor, following=target_user).exists():
        return 'following'

    if (
        target_profile.who_can_follow == Profile.FollowPolicy.REQUEST
        or target_profile.is_private
    ):
        FollowRequest.objects.update_or_create(
            requester=actor,
            target=target_user,
            defaults={'status': FollowRequest.Status.PENDING, 'handled_at': None},
        )
        recount(actor)
        recount(target_user)
        return 'requested'

    Follow.objects.create(follower=actor, following=target_user)
    recount(actor)
    recount(target_user)
    return 'following'


@transaction.atomic
def unfollow(actor, target_user):
    Follow.objects.filter(follower=actor, following=target_user).delete()
    FollowRequest.objects.filter(requester=actor, target=target_user).delete()
    recount(actor)
    recount(target_user)
    return 'unfollowed'


@transaction.atomic
def accept_follow_request(request_user, request_id):
    follow_request = (
        FollowRequest.objects.select_related('requester', 'target')
        .filter(
            id=request_id,
            target=request_user,
            status=FollowRequest.Status.PENDING,
        )
        .first()
    )
    if not follow_request or Block.blocks(
        follow_request.requester_id, follow_request.target_id
    ):
        return False
    follow_request.status = FollowRequest.Status.ACCEPTED
    follow_request.handled_at = timezone.now()
    follow_request.save(update_fields=['status', 'handled_at'])
    Follow.objects.get_or_create(
        follower=follow_request.requester, following=follow_request.target
    )
    recount(follow_request.requester)
    recount(follow_request.target)
    return True


@transaction.atomic
def decline_follow_request(request_user, request_id):
    follow_request = FollowRequest.objects.filter(
        id=request_id,
        target=request_user,
        status=FollowRequest.Status.PENDING,
    ).first()
    if not follow_request:
        return False
    follow_request.status = FollowRequest.Status.DECLINED
    follow_request.handled_at = timezone.now()
    follow_request.save(update_fields=['status', 'handled_at'])
    return True


@transaction.atomic
def block(actor, target_user):
    if actor.id == target_user.id:
        return 'self'
    Block.objects.get_or_create(blocker=actor, blocked=target_user)
    Follow.objects.filter(follower=actor, following=target_user).delete()
    Follow.objects.filter(follower=target_user, following=actor).delete()
    FollowRequest.objects.filter(requester=actor, target=target_user).delete()
    FollowRequest.objects.filter(requester=target_user, target=actor).delete()
    recount(actor)
    recount(target_user)
    _invalidate_notification_badges(actor.id, target_user.id)
    return 'blocked'


@transaction.atomic
def unblock(actor, target_user):
    Block.objects.filter(blocker=actor, blocked=target_user).delete()
    _invalidate_notification_badges(actor.id, target_user.id)
    return 'unblocked'


@transaction.atomic
def mute(actor, target_user):
    if actor.id == target_user.id:
        return 'self'
    Mute.objects.get_or_create(muter=actor, muted=target_user)
    _invalidate_notification_badges(actor.id)
    return 'muted'


@transaction.atomic
def unmute(actor, target_user):
    Mute.objects.filter(muter=actor, muted=target_user).delete()
    _invalidate_notification_badges(actor.id)
    return 'unmuted'


def _invalidate_notification_badges(*user_ids):
    from notifications.services import invalidate_badge

    for user_id in user_ids:
        invalidate_badge(user_id)


@transaction.atomic
def restrict(actor, target_user):
    if actor.id == target_user.id:
        return 'self'
    Restrict.objects.get_or_create(restrictor=actor, restricted=target_user)
    return 'restricted'


@transaction.atomic
def unrestrict(actor, target_user):
    Restrict.objects.filter(restrictor=actor, restricted=target_user).delete()
    return 'unrestricted'


@transaction.atomic
def add_close_friend(owner, friend_user):
    if owner.id == friend_user.id:
        return 'self'
    CloseFriend.objects.get_or_create(owner=owner, friend=friend_user)
    return 'added'


@transaction.atomic
def remove_close_friend(owner, friend_user):
    CloseFriend.objects.filter(owner=owner, friend=friend_user).delete()
    return 'removed'
