from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from .models import ModAction, ModerationAppeal, Report, UserBan, UserWarning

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
        url='/moderation/appeals/',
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
        url='/moderation/appeals/',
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


def appeal_target_owner(action):
    """Return the affected account only while an action is appealable."""
    from django.contrib.auth import get_user_model
    from posts.models import Comment, Post

    target = None
    try:
        if action.target_content_type_id:
            target = action.target_content_type.get_object_for_this_type(
                pk=action.target_object_id
            )
    except Exception:
        return None

    if action.action == ModAction.Action.REMOVE_POST and isinstance(target, Post):
        return target.user if target.state == Post.State.REMOVED else None
    if action.action == ModAction.Action.REMOVE_COMMENT and isinstance(target, Comment):
        return target.author if target.is_deleted else None
    if action.action == ModAction.Action.SUSPEND_USER and isinstance(
        target, get_user_model()
    ):
        return target if target.profile.is_suspended else None
    return None


def appealable_actions(user):
    """Return current, still-effective content removals and suspensions."""
    from django.contrib.contenttypes.models import ContentType
    from posts.models import Comment, Post

    removed_posts = Post.objects.filter(
        user=user, state=Post.State.REMOVED
    ).values_list('pk', flat=True)
    removed_comments = Comment.objects.filter(
        author=user, is_deleted=True
    ).values_list('pk', flat=True)
    post_type = ContentType.objects.get_for_model(Post)
    comment_type = ContentType.objects.get_for_model(Comment)
    user_type = ContentType.objects.get_for_model(user)

    conditions = (
        (ModAction.Action.REMOVE_POST, post_type.pk, removed_posts),
        (ModAction.Action.REMOVE_COMMENT, comment_type.pk, removed_comments),
    )
    from django.db.models import Q

    query = Q(pk__in=[])
    for action_name, content_type_id, object_ids in conditions:
        query |= Q(
            action=action_name,
            target_content_type_id=content_type_id,
            target_object_id__in=object_ids,
        )
    if user.profile.is_suspended:
        query |= Q(
            action=ModAction.Action.SUSPEND_USER,
            target_content_type_id=user_type.pk,
            target_object_id=user.pk,
        )
    return (
        ModAction.objects.filter(query)
        .exclude(appeal__isnull=False)
        .select_related('actor', 'target_content_type')
        .order_by('-created_at')
    )


@transaction.atomic
def submit_appeal(user, action_id, statement):
    try:
        action_id = int(action_id)
    except (TypeError, ValueError):
        return None
    action = ModAction.objects.select_for_update().filter(pk=action_id).first()
    statement = (statement or '').strip()[:1000]
    if not action or not statement or appeal_target_owner(action) != user:
        return None
    if ModerationAppeal.objects.filter(action=action).exists():
        return None
    return ModerationAppeal.objects.create(
        action=action, user=user, statement=statement
    )


@transaction.atomic
def review_appeal(moderator, appeal_id, decision, reason=''):
    reason = (reason or '').strip()[:1000]
    appeal = (
        ModerationAppeal.objects.select_for_update()
        .select_related('action__actor')
        .filter(pk=appeal_id, status=ModerationAppeal.Status.PENDING)
        .first()
    )
    if (
        appeal is None
        or not reason
        or not is_moderator(moderator)
        or appeal.action.actor_id == moderator.pk
        or decision not in (ModerationAppeal.Status.UPHELD, ModerationAppeal.Status.REVERSED)
    ):
        return False

    if decision == ModerationAppeal.Status.REVERSED:
        if appeal.action.action == ModAction.Action.REMOVE_POST:
            from posts.models import Post

            post = Post.objects.filter(pk=appeal.action.target_object_id).first()
            if post is None or post.state != Post.State.REMOVED:
                return False
            restore_post(moderator, post, reason or 'Reversed after appeal')
        elif appeal.action.action == ModAction.Action.REMOVE_COMMENT:
            from posts.models import Comment

            comment = Comment.objects.filter(pk=appeal.action.target_object_id).first()
            if comment is None or not comment.is_deleted:
                return False
            restore_comment(moderator, comment, reason or 'Reversed after appeal')
        elif appeal.action.action == ModAction.Action.SUSPEND_USER:
            from django.contrib.auth import get_user_model

            user = get_user_model().objects.filter(
                pk=appeal.action.target_object_id
            ).first()
            if user is None or not user.profile.is_suspended:
                return False
            unsuspend_user(moderator, user, reason or 'Reversed after appeal')
        else:
            return False

    appeal.status = decision
    appeal.reviewer = moderator
    appeal.resolution_reason = reason
    appeal.save(update_fields=['status', 'reviewer', 'resolution_reason', 'updated_at'])

    from notifications.services import notify

    notify(
        recipient=appeal.user,
        verb='moderation',
        message=(
            'Your moderation appeal was reviewed. The decision was reversed.'
            if decision == ModerationAppeal.Status.REVERSED
            else 'Your moderation appeal was reviewed. The decision was upheld.'
        ),
    )
    return True


@transaction.atomic
def restore_comment(moderator, comment, reason=''):
    from django.db.models import F
    from posts.models import Post

    if comment.is_deleted:
        comment.is_deleted = False
        comment.save(update_fields=['is_deleted'])
        Post.objects.filter(pk=comment.post_id).update(comment_count=F('comment_count') + 1)
    log_action(moderator, ModAction.Action.RESTORE_COMMENT, comment, reason)
