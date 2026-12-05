from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from core.pagination import page as keyset_page
from core.ratelimit import rate_limit
from core.redirects import safe_next

from .models import Notification
from .services import invalidate_badge, unread_count

PAGE_SIZE = 30


@login_required
def list_notifications(request):
    queryset = Notification.objects.filter(recipient=request.user).select_related(
        'actor', 'actor__profile'
    )
    unread_only = request.GET.get('unread') == '1'
    if unread_only:
        queryset = queryset.filter(is_read=False)

    notifications, next_cursor, has_next = keyset_page(
        queryset, request.GET.get('cursor'), PAGE_SIZE
    )
    return render(
        request,
        'notifications/list.html',
        {
            'notifications': notifications,
            'unread': unread_count(request.user),
            'unread_only': unread_only,
            'next_cursor': next_cursor,
            'has_next': has_next,
        },
    )


@login_required
@require_POST
@rate_limit(120, 60, 'notifications:read')
def mark_read(request, pk):
    Notification.objects.filter(id=pk, recipient=request.user).update(is_read=True)
    invalidate_badge(request.user.pk)
    return safe_next(request, 'notifications:list')


@login_required
@require_POST
@rate_limit(30, 60, 'notifications:read_all')
def mark_all_read(request):
    updated = Notification.objects.filter(
        recipient=request.user, is_read=False
    ).update(is_read=True)
    invalidate_badge(request.user.pk)
    messages.success(request, '%d notification(s) marked as read.' % updated)
    return redirect('notifications:list')


@login_required
@require_POST
@rate_limit(60, 60, 'notifications:delete')
def delete_notification(request, pk):
    Notification.objects.filter(id=pk, recipient=request.user).delete()
    invalidate_badge(request.user.pk)
    return safe_next(request, 'notifications:list')