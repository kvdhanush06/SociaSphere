from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.http import StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.ratelimit import rate_limit

from .models import DataExportRequest, DeletionRequest
from .services import stream_user_export

GRACE_DAYS = 14
EXPORTS_PER_HOUR = 3
DELETE_REQUESTS_PER_DAY = 3


@login_required
@rate_limit(EXPORTS_PER_HOUR, 3600, 'privacy:export')
def export(request):
    """Stream the account data as a JSON download."""
    export_request = DataExportRequest.objects.create(user=request.user)
    response = StreamingHttpResponse(
        stream_user_export(request.user, export_request),
        content_type='application/json',
    )
    response['Content-Disposition'] = (
        'attachment; filename="sociasphere-%s-data.json"' % request.user.username
    )
    response['Cache-Control'] = 'private, no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    return response


@login_required
def delete_account(request):
    pending = DeletionRequest.objects.filter(
        user=request.user, cancelled_at__isnull=True
    ).first()

    if request.method == 'POST':
        if request.POST.get('confirm') != 'DELETE':
            messages.error(request, 'Type DELETE to confirm.')
            return redirect('privacy:delete')

        if not request.POST.get('password'):
            # The session cookie alone should not be able to destroy an account.
            messages.error(request, 'Enter your password to confirm.')
            return redirect('privacy:delete')

        if not request.user.check_password(request.POST['password']):
            messages.error(request, 'That password was not correct.')
            return redirect('privacy:delete')

        if pending is not None:
            messages.info(request, 'Deletion is already scheduled.')
            return redirect('privacy:delete')

        DeletionRequest.objects.create(
            user=request.user,
            effective_at=timezone.now() + timedelta(days=GRACE_DAYS),
        )
        messages.warning(
            request,
            'Your account will be deleted in %d days. Sign back in before then '
            'to cancel it.' % GRACE_DAYS,
        )
        # The session ends here, but the user can sign in again and cancel from
        # the settings page, which is what the message above promises.
        logout(request)
        return redirect('feeds:home')

    return render(
        request,
        'privacy/delete.html',
        {'pending': pending, 'grace_days': GRACE_DAYS},
    )


@login_required
@require_POST
@rate_limit(DELETE_REQUESTS_PER_DAY, 86400, 'privacy:delete')
def cancel_deletion(request):
    updated = DeletionRequest.objects.filter(
        user=request.user, cancelled_at__isnull=True
    ).update(cancelled_at=timezone.now())
    if updated:
        messages.success(request, 'Account deletion cancelled.')
    else:
        messages.info(request, 'There was no pending deletion.')
    return redirect('accounts:settings')


@login_required
@require_POST
@rate_limit(10, 3600, 'privacy:password_check')
def verify_password(request):
    """Small helper used before the most destructive actions."""
    try:
        validate_password(request.POST.get('password', ''), request.user)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        return redirect('accounts:settings')

    if not request.user.check_password(request.POST['password']):
        messages.error(request, 'That password was not correct.')
        return redirect('accounts:settings')

    messages.success(request, 'Password confirmed.')
    return redirect('accounts:settings')
