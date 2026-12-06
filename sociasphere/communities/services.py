from django.db import transaction
from django.utils.text import slugify

from .models import (
    Community,
    CommunityBan,
    CommunityJoinRequest,
    CommunityMember,
)


def role_of(user, community):
    if not getattr(user, 'is_authenticated', False):
        return None
    return CommunityMember.objects.filter(
        community=community, user=user
    ).values_list('role', flat=True).first()


def is_moderator(user, community):
    return role_of(user, community) in (
        CommunityMember.Role.OWNER,
        CommunityMember.Role.MODERATOR,
    )


def is_member(user, community):
    return role_of(user, community) is not None


def membership(user, community):
    """The membership row, or None. One query rather than a role then a row."""
    if not getattr(user, 'is_authenticated', False):
        return None
    return CommunityMember.objects.filter(
        community=community, user=user
    ).first()


def is_banned(user, community):
    return CommunityBan.objects.filter(community=community, user=user).exists()


def can_view(user, community):
    if community.is_public:
        return True
    return membership(user, community) is not None


def unique_slug(name):
    base = slugify(name)[:50] or 'community'
    candidate = base
    suffix = 2
    while Community.objects.filter(slug=candidate).exists():
        candidate = '%s-%d' % (base, suffix)
        suffix += 1
    return candidate


@transaction.atomic
def join(user, community):
    if is_banned(user, community):
        return 'banned'
    if is_member(user, community):
        return 'joined'

    if community.visibility == Community.Visibility.PRIVATE:
        _, created = CommunityJoinRequest.objects.get_or_create(
            community=community, user=user
        )
        if not created:
            return 'requested'

        # Only notify the people who can act on it, and only the first time.
        from notifications.services import notify

        for record in community.memberships.filter(
            role__in=(CommunityMember.Role.OWNER, CommunityMember.Role.MODERATOR)
        ).select_related('user'):
            notify(
                recipient=record.user,
                actor=user,
                verb='system',
                message='%s asked to join %s.' % (user.username, community.name),
                url='/communities/%s/?tab=requests' % community.slug,
                dedupe_minutes=60,
            )
        return 'requested'

    CommunityMember.objects.create(
        community=community, user=user, role=CommunityMember.Role.MEMBER
    )
    recount(community)
    return 'joined'


def _delete_join_request(actor, community, user):
    if not is_moderator(actor, community):
        return 'forbidden'

    deleted, _ = CommunityJoinRequest.objects.filter(
        community=community, user=user
    ).delete()
    return 'missing' if not deleted else None


@transaction.atomic
def approve_join_request(actor, community, user):
    result = _delete_join_request(actor, community, user)
    if result:
        return result

    CommunityMember.objects.get_or_create(
        community=community, user=user, defaults={'role': CommunityMember.Role.MEMBER}
    )
    recount(community)

    from notifications.services import notify

    notify(
        recipient=user,
        actor=actor,
        verb='system',
        message='Your request to join %s was approved.' % community.name,
        url='/communities/%s/' % community.slug,
    )
    return 'approved'


@transaction.atomic
def decline_join_request(actor, community, user):
    result = _delete_join_request(actor, community, user)
    return result or 'declined'


@transaction.atomic
def invite(actor, community, invitee):
    if not is_moderator(actor, community):
        return 'forbidden'
    if is_banned(invitee, community):
        return 'banned'

    from .models import CommunityInvite

    CommunityInvite.objects.get_or_create(
        community=community, invitee=invitee, defaults={'inviter': actor}
    )
    from notifications.services import notify

    notify(
        recipient=invitee,
        actor=actor,
        verb='system',
        message='%s invited you to %s.' % (actor.username, community.name),
        url='/communities/%s/' % community.slug,
    )
    return 'invited'


@transaction.atomic
def leave(user, community):
    if is_moderator(user, community):
        heir = (
            CommunityMember.objects.filter(community=community)
            .exclude(user=user)
            .order_by('joined_at')
            .first()
        )
        if heir is None:
            return 'last_owner'
        heir.role = CommunityMember.Role.OWNER
        heir.save(update_fields=['role'])

    CommunityMember.objects.filter(community=community, user=user).delete()
    recount(community)
    return 'left'


@transaction.atomic
def set_role(actor, community, user, role):
    """Owner-only role changes.

    Refuses to remove the last owner, because a community with no owner cannot
    promote anybody and is stuck permanently.
    """
    if role_of(actor, community) != CommunityMember.Role.OWNER:
        return 'forbidden'
    if role not in CommunityMember.Role.values:
        return 'invalid'

    target = CommunityMember.objects.filter(
        community=community, user=user
    ).first()
    if target is None:
        return 'not_a_member'

    demoting_owner = (
        target.role == CommunityMember.Role.OWNER
        and role != CommunityMember.Role.OWNER
    )
    if demoting_owner:
        owners = CommunityMember.objects.filter(
            community=community, role=CommunityMember.Role.OWNER
        ).count()
        if owners <= 1:
            return 'last_owner'

    target.role = role
    target.save(update_fields=['role'])

    from notifications.services import notify

    notify(
        recipient=user,
        actor=actor,
        verb='system',
        message='You are now %s in %s.' % (role, community.name),
        url='/communities/%s/' % community.slug,
    )
    return 'updated'


@transaction.atomic
def remove_member(actor, community, user, ban=False, reason=''):
    if not is_moderator(actor, community):
        return 'forbidden'
    if user.pk == actor.pk:
        return 'self'

    record = CommunityMember.objects.filter(
        community=community, user=user
    ).first()
    if record is None:
        return 'not_a_member'

    if record.role == CommunityMember.Role.OWNER:
        if role_of(actor, community) != CommunityMember.Role.OWNER:
            return 'forbidden'
        owners = CommunityMember.objects.filter(
            community=community, role=CommunityMember.Role.OWNER
        ).count()
        if owners <= 1:
            return 'last_owner'

    record.delete()
    if ban:
        CommunityBan.objects.get_or_create(
            community=community,
            user=user,
            defaults={'created_by': actor, 'reason': reason[:300]},
        )

    from .models import CommunityModAction

    CommunityModAction.objects.create(
        community=community,
        moderator=actor,
        kind=CommunityModAction.Kind.BAN if ban else CommunityModAction.Kind.KICK,
        target_user=user,
        detail=reason[:300],
    )
    recount(community)
    return 'banned' if ban else 'removed'


def log_action(community, actor, kind, target_user=None, target_id=None, detail=''):
    from .models import CommunityModAction

    return CommunityModAction.objects.create(
        community=community,
        moderator=actor,
        kind=kind,
        target_user=target_user,
        target_id=target_id,
        detail=detail[:300],
    )


def recount(community):
    from posts.models import Post

    Community.objects.filter(pk=community.pk).update(
        member_count=CommunityMember.objects.filter(community=community).count(),
        post_count=community.posts.filter(state=Post.State.PUBLISHED).count(),
    )
