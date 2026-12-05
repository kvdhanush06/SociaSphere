from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from .models import ModAction, Report, UserBan, UserWarning

DEDUPE_WINDOW = timezone.timedelta(days=1)
MAX_SUSPENSION_DAYS = 365
MAX_SUSPENSION_YEARS = 100


def is_moderator(user):
    """Moderator is a profile flag, not Django's admin-site staff flag.

    is_staff also grants the whole admin site, so using it as the moderation
    gate hands that site to anyone who was only meant to review reports.
    """
    if not getattr(user, 'is_authenticated', False):
        return False
    profile = getattr(user, 'profile', None)
    return bool(profile and profile.can_moderate)


@transaction.atomic
def file_report(reporter, target, reason, details=''):
    """File a report, collapsing repeats on the same target into one row.

    *reporter* is None for the automatic reports raised by the spam heuristics.
    One row per target regardless of reason, otherwise five different reasons
    against the same post buys five permanent rows at the top of the queue.
    """
    content_type = ContentType.objects.get_for_model(target)
    cutoff = timezone.now() - DEDUPE_WINDOW

    existing = (
        Report.objects.select_for_update()
        .filter(
            target_content_type=content_type,
            target_object_id=target.pk,
            created_at__gte=cutoff,
        )
        .first()
    )
    if existing is not None:
        if existing.status == Report.Status.PENDING and reporter is not None:
            existing.reporter = reporter
            existing.details = details[:1000]
            existing.save(update_fields=['reporter', 'details', 'updated_at'])
        return existing, False

    report = Report.objects.create(
        reporter=reporter,
        target_content_type=content_type,
        target_object_id=target.pk,
        reason=reason,
        details=details[:1000],
    )
    return report, True


@transaction.atomic
def remove_post(moderator, post, reason=''):
    from posts.models import Post
    from posts.services import refresh_post_count

    Post.objects.filter(pk=post.pk).update(state=Post.State.REMOVED)
    refresh_post_count(post.user)
    if post.community_id:
        from communities.services import recount

        recount(post.community)
    log_action(moderator, ModAction.Action.REMOVE_POST, post, reason)

    from notifications.services import notify

    notify(
        recipient=post.user,
        verb='moderation',
        message='A moderator removed one of your posts.',
        url='/posts/%s/' % post.pk,
    )


@transaction.atomic
def restore_post(moderator, post, reason=''):
    from posts.models import Post
    from posts.services import refresh_post_count

    Post.objects.filter(pk=post.pk).update(state=Post.State.PUBLISHED)
    refresh_post_count(post.user)
    if post.community_id:
        from communities.services import recount

        recount(post.community)
    log_action(moderator, ModAction.Action.RESTORE_POST, post, reason)

    from notifications.services import notify

    notify(
        recipient=post.user,
        verb='moderation',
        message='A moderator restored one of your posts.',
        url='/posts/%s/' % post.pk,
    )


@transaction.atomic
def remove_comment(moderator, comment, reason=''):
    from posts.models import Post

    if not comment.is_deleted:
        comment.is_deleted = True
        comment.save(update_fields=['is_deleted'])
        # The count lives on the post, so removing a comment has to move it or
        # the number on the post stops matching what is rendered.
        Post.objects.filter(pk=comment.post_id).update(
            comment_count=Greatest(F('comment_count') - 1, Value(0))
        )
    log_action(moderator, ModAction.Action.REMOVE_COMMENT, comment, reason)


@transaction.atomic
def warn_user(moderator, user, reason=''):
    UserWarning.objects.create(moderator=moderator, user=user, reason=reason[:500])
    log_action(moderator, ModAction.Action.WARN_USER, user, reason)

    from notifications.services import notify

    notify(
        recipient=user,
        verb='moderation',
        message='A moderator left a warning on your account.',
    )


@transaction.atomic
def suspend_user(moderator, user, days, reason=''):
    from accounts.models import Profile

    days = max(1, min(int(days), MAX_SUSPENSION_DAYS))
    until = timezone.now() + timezone.timedelta(days=days)
    Profile.objects.filter(user=user).update(suspended_until=until)
    log_action(moderator, ModAction.Action.SUSPEND_USER, user, reason)

    from notifications.services import notify

    notify(
        recipient=user,
        verb='moderation',
        message='Your account is suspended until %s.' % until.strftime('%Y-%m-%d'),
    )


@transaction.atomic
def unsuspend_user(moderator, user, reason=''):
    from accounts.models import Profile

    Profile.objects.filter(user=user).update(suspended_until=None)
    log_action(moderator, ModAction.Action.UNSUSPEND_USER, user, reason)

    from notifications.services import notify

    notify(recipient=user, verb='moderation', message='Your suspension has ended.')


@transaction.atomic
def ban_user(moderator, user, reason=''):
    """Permanent ban. Backed by is_active=False so login is refused outright."""
    from accounts.models import Profile
    from django.contrib.auth.models import User

    Profile.objects.filter(user=user).update(suspended_until=None)
    UserBan.objects.update_or_create(
        user=user, defaults={'moderator': moderator, 'reason': reason[:500], 'lifted_at': None}
    )
    User.objects.filter(pk=user.pk).update(is_active=False)
    log_action(moderator, ModAction.Action.BAN_USER, user, reason)

    from notifications.services import notify

    notify(recipient=user, verb='moderation', message='Your account has been banned.')


@transaction.atomic
def unban_user(moderator, user, reason=''):
    from django.contrib.auth.models import User

    UserBan.objects.filter(user=user, lifted_at__isnull=True).update(
        lifted_at=timezone.now()
    )
    User.objects.filter(pk=user.pk).update(is_active=True)
    log_action(moderator, ModAction.Action.UNBAN_USER, user, reason)


def is_banned(user):
    return UserBan.objects.filter(user=user, lifted_at__isnull=True).exists()


@transaction.atomic
def set_verified(moderator, user, verified, reason=''):
    from accounts.models import Profile

    Profile.objects.filter(user=user).update(
        is_verified=verified,
        verified_at=timezone.now() if verified else None,
    )
    action = (
        ModAction.Action.VERIFY_USER if verified else ModAction.Action.UNVERIFY_USER
    )
    log_action(moderator, action, user, reason)


@transaction.atomic
def mark_handled(moderator, report, status, reason=''):
    report.status = status
    report.handled_by = moderator
    report.save(update_fields=['status', 'handled_by', 'updated_at'])
    if status == Report.Status.DISMISSED:
        log_action(moderator, ModAction.Action.DISMISS_REPORT, report, reason)


def log_action(actor, action, target, reason=''):
    content_type = ContentType.objects.get_for_model(target) if target is not None else None
    return ModAction.objects.create(
        actor=actor,
        action=action,
        target_content_type=content_type,
        target_object_id=getattr(target, 'pk', None),
        reason=reason[:500],
    )