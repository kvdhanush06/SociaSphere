import base64
import logging
import secrets

from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.deprecation import MiddlewareMixin
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import timezone

log = logging.getLogger('sociasphere.requests')


def make_nonce():
    return base64.b64encode(secrets.token_bytes(16)).decode('ascii')


def same_origin(request, candidate):
    return bool(candidate) and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    )


class SuspensionMiddleware:
    """Refuses writes from suspended accounts while leaving browsing alone."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'POST' and request.user.is_authenticated:
            profile = getattr(request.user, 'profile', None)
            if profile is not None and profile.is_suspended:
                # Logging out has to stay reachable, otherwise a suspended
                # account has no way to end its session.
                allowed_suspended_posts = {
                    reverse('accounts:logout'),
                    reverse('moderation:appeal_submit'),
                }
                if request.path not in allowed_suspended_posts:
                    messages.error(
                        request,
                        'Your account is suspended, so that action was blocked. '
                        'It becomes available again once the suspension ends.',
                    )
                    target = request.META.get('HTTP_REFERER') or ''
                    if not same_origin(request, target):
                        target = reverse('accounts:settings')
                    return redirect(target)
        return self.get_response(request)


class ContentSecurityPolicyMiddleware(MiddlewareMixin):
    """Emits the CSP with a per-request nonce so inline scripts stay scoped."""

    def process_request(self, request):
        request.csp_nonce = make_nonce()

    def process_response(self, request, response):
        from django.conf import settings

        policies = []
        for directive, values in settings.CSP.items():
            parts = list(values)
            if directive == 'script-src':
                parts.append("'nonce-%s'" % request.csp_nonce)
            policies.append('%s %s' % (directive, ' '.join(parts)))

        header = '; '.join(policies)
        header_name = (
            'Content-Security-Policy-Report-Only'
            if settings.CSP_REPORT_ONLY
            else 'Content-Security-Policy'
        )
        response.headers.setdefault(header_name, header)
        response.headers.setdefault('Permissions-Policy', settings.PERMISSIONS_POLICY)
        response.headers.setdefault('X-Permitted-Cross-Domain-Policies', 'none')
        return response


class RequestTimingMiddleware(MiddlewareMixin):
    """Adds an X-Request-Duration header and logs anything unusually slow."""

    SLOW_MS = 1500

    def process_request(self, request):
        request.started_at = timezone.now()

    def process_response(self, request, response):
        started = getattr(request, 'started_at', None)
        if started is None:
            return response

        elapsed_ms = (timezone.now() - started).total_seconds() * 1000
        response.headers['X-Request-Duration'] = '%d' % round(elapsed_ms)
        if elapsed_ms > self.SLOW_MS:
            log.warning(
                '%s %s took %dms',
                request.method,
                request.path,
                round(elapsed_ms),
            )
        return response


def rate_limited_response(request, message='Too many requests. Give it a moment.'):
    if request.headers.get('HX-Request') == 'true':
        return HttpResponse(message, status=429)
    return HttpResponse(
        '<h1>Too many requests</h1><p>%s</p>' % message,
        status=429,
        content_type='text/html; charset=utf-8',
    )
