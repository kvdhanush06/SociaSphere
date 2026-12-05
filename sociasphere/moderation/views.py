from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.pagination import page as keyset_page
from core.ratelimit import rate_limit
from core.redirects import safe_next
from messaging.models import Message
from posts.models import Comment, Post

from . import services
from .models import ModAction, ModerationAppeal, Report

PANEL_PAGE_SIZE = 40

REPORTABLE = {
    'post': Post,
    'comment': Comment,
    'message': Message,
    'user': get_user_model(),
    'community': None,
}


def _moderator_required(user):
    return services.is_moderator(user)


moderator_required = user_passes_test(_moderator_required)


def _reportable_model(target_type):
    model = REPORTABLE.get(target_type)
    if model is None and target_type == 'community':
        from communities.models import Community

        model = Community
    return model


def _can_report(target, target_type, user):
    """A report is only accepted for something the reporter can actually see.

    Without this the endpoint walks ids and the difference between a 404 and a
    redirect tells an attacker which private message ids exist.
    """
    if target_type == 'post':
        from posts.views import can_view_post

        return can_view_post(target, user) is True

    if target_type == 'comment':
        from posts.views import can_view_post

        return can_view_post(target.post, user) is True

    if target_type == 'message':
        from messaging.services import is_member

        return is_member(user, target.conversation)

    if target_type == 'community':
        from communities.services import can_view

        return can_view(user, target)

    if target_type == 'user':
        from graphs.models import Block

        return target.pk != user.pk and not Block.blocks(user.pk, target.pk)

    return False


@login_required
@require_POST
@rate_limit(10, 3600, 'moderation:report')
def report_target(request):
    target_type = (request.POST.get('target_type') or '').strip()
    target_id = request.POST.get('target_id')
    reason = request.POST.get('reason', Report.Reason.OTHER)
    details = (request.POST.get('details') or '')[:1000]

    model = _reportable_model(target_type)
    if model is None or not target_id:
        return HttpResponse('Invalid report target.', status=400)

    try:
        target = model.objects.get(id=int(target_id))
    except (model.DoesNotExist, ValueError, TypeError):
        return HttpResponse('Target not found.', status=404)

    if not _can_report(target, target_type, request.user):
        raise PermissionDenied

    if reason not in Report.Reason.values:
        reason = Report.Reason.OTHER

    _, created = services.file_report(request.user, target, reason, details)
    messages.success(
        request,
        'Report submitted. Thanks for helping keep SociaSphere safe.'
        if created
        else 'That was already reported recently.',
    )
    return safe_next(request, 'feeds:home')


@moderator_required
def panel(request):
    status = request.GET.get('status', Report.Status.PENDING)
    if status not in Report.Status.values:
        status = Report.Status.PENDING

    queryset = (
        Report.objects.filter(status=status)
        .select_related('reporter', 'target_content_type')
        .order_by('-created_at', '-id')
    )
    reports, next_cursor, has_next = keyset_page(
        queryset, request.GET.get('cursor'), PANEL_PAGE_SIZE
    )

    user_type = ContentType.objects.get_for_model(get_user_model())
    offender_counts = dict(
        Report.objects.filter(target_content_type=user_type)
        .values('target_object_id')
        .annotate(n=Count('id'))
        .values_list('target_object_id', 'n')
    )

    enriched = []
    for report in reports:
        target = None
        try:
            target = report.target_content_type.get_object_for_this_type(
                pk=report.target_object_id
            )
        except Exception:
            target = None
        enriched.append(
            {
                'report': report,
                'target': target,
                'target_reports': (
                    offender_counts.get(report.target_object_id, 0)
                    if report.target_content_type_id == user_type.id
                    else 0
                ),
            }
        )

    return render(
        request,
        'moderation/panel.html',
        {
            'reports': enriched,
            'status': status,
            'statuses': Report.Status.choices,
            'reasons': Report.Reason.choices,
            'actions': ModAction.objects.select_related('actor', 'target_content_type')[
                :50
            ],
            'next_cursor': next_cursor,
            'has_next': has_next,
        },
    )


def _resolve_target(report):
    try:
        return report.target_content_type.get_object_for_this_type(
            pk=report.target_object_id
        )
    except Exception:
        return None


def _guard_self(moderator, target):
    if isinstance(target, get_user_model()) and (
        target.pk == moderator.pk or target.is_superuser
    ):
        raise PermissionDenied


@moderator_required
@require_POST
@rate_limit(60, 300, 'moderation:act')
def act(request, pk):
    report = get_object_or_404(Report, id=pk)
    action = request.POST.get('action')
    reason = (request.POST.get('reason') or '')[:500]
    target = _resolve_target(report)

    is_user_target = isinstance(target, get_user_model())
    if is_user_target:
        _guard_self(request.user, target)

    if action == 'remove_post' and isinstance(target, Post):
        services.remove_post(request.user, target, reason)
        status = Report.Status.ACTIONED
    elif action == 'restore_post' and isinstance(target, Post):
        services.restore_post(request.user, target, reason)
        status = Report.Status.ACTIONED
    elif action == 'remove_comment' and isinstance(target, Comment):
        services.remove_comment(request.user, target, reason)
        status = Report.Status.ACTIONED
    elif action == 'warn' and is_user_target:
        services.warn_user(request.user, target, reason)
        status = Report.Status.ACTIONED
    elif action == 'ban' and is_user_target:
        services.ban_user(request.user, target, reason)
        status = Report.Status.ACTIONED
    elif action == 'unban' and is_user_target:
        services.unban_user(request.user, target, reason)
        status = Report.Status.REVIEWED
    elif action == 'verify' and is_user_target:
        services.set_verified(request.user, target, True, reason)
        status = Report.Status.ACTIONED
    elif action == 'dismiss':
        services.mark_handled(
            request.user, report, Report.Status.DISMISSED, reason
        )
        messages.success(request, 'Report dismissed.')
        return redirect('moderation:panel')
    else:
        return HttpResponse('That action does not apply to this target.', status=400)

    services.mark_handled(request.user, report, status, reason)
    messages.success(request, 'Moderation action applied.')
    return redirect('moderation:panel')


@moderator_required
@require_POST
@rate_limit(30, 300, 'moderation:suspend')
def direct_suspend(request, pk):
    target = get_object_or_404(get_user_model(), id=pk)
    _guard_self(request.user, target)

    raw_days = request.POST.get('days', '7')
    try:
        days = max(1, min(int(raw_days), services.MAX_SUSPENSION_DAYS))
    except (TypeError, ValueError):
        days = 7

    services.suspend_user(
        request.user, target, days=days, reason=request.POST.get('reason', '')
    )
    messages.success(request, '@%s suspended for %d day(s).' % (target.username, days))
    return safe_next(request, 'moderation:panel')


@moderator_required
@require_POST
@rate_limit(30, 300, 'moderation:suspend')
def direct_unsuspend(request, pk):
    target = get_object_or_404(get_user_model(), id=pk)
    services.unsuspend_user(request.user, target, reason='direct action')
    messages.success(request, '@%s suspension lifted.' % target.username)
    return safe_next(request, 'moderation:panel')


@moderator_required
@require_POST
@rate_limit(30, 300, 'moderation:suspend')
def act_suspend_days(request, pk):
    report = get_object_or_404(Report, id=pk)
    target = _resolve_target(report)
    if not isinstance(target, get_user_model()):
        return HttpResponse('That report is not about a user.', status=400)

    _guard_self(request.user, target)

    try:
        days = max(1, min(int(request.POST.get('days', 7)), services.MAX_SUSPENSION_DAYS))
    except (TypeError, ValueError):
        days = 7

    services.suspend_user(
        request.user, target, days=days, reason=request.POST.get('reason', '')
    )
    services.mark_handled(request.user, report, Report.Status.ACTIONED)
    messages.success(
        request, '@%s suspended for %d day(s).' % (target.username, days)
    )
    return redirect('moderation:panel')


@login_required
def my_appeals(request):
    return render(
        request,
        'moderation/appeals.html',
        {
            'appealable_actions': services.appealable_actions(request.user),
            'appeals': ModerationAppeal.objects.filter(user=request.user)
            .select_related('action', 'reviewer'),
        },
    )


@login_required
@require_POST
@rate_limit(5, 3600, 'moderation:appeal')
def submit_appeal(request):
    appeal = services.submit_appeal(
        request.user,
        request.POST.get('action_id'),
        request.POST.get('statement'),
    )
    if appeal is None:
        raise Http404
    messages.success(request, 'Your appeal was submitted for independent review.')
    return redirect('moderation:my_appeals')


@moderator_required
def appeals_panel(request):
    appeals = (
        ModerationAppeal.objects.filter(status=ModerationAppeal.Status.PENDING)
        .select_related('action__actor', 'user')[:200]
    )
    return render(request, 'moderation/appeals_panel.html', {'appeals': appeals})


@moderator_required
@require_POST
@rate_limit(60, 300, 'moderation:appeal_review')
def review_appeal(request, pk):
    decision = request.POST.get('decision')
    if decision not in (ModerationAppeal.Status.UPHELD, ModerationAppeal.Status.REVERSED):
        return HttpResponse('Invalid appeal decision.', status=400)
    if not services.review_appeal(
        request.user,
        pk,
        decision,
        request.POST.get('reason', ''),
    ):
        raise Http404
    messages.success(request, 'Appeal decision recorded.')
    return redirect('moderation:appeals_panel')
