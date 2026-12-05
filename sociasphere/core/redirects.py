from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def _resolve(fallback, extra):
    if callable(fallback):
        return fallback()
    if isinstance(fallback, (tuple, list)):
        return reverse(fallback[0], kwargs=fallback[1] or None, **extra)
    return reverse(fallback, **extra)


def safe_target(request, fallback, param='next', **extra):
    """Return a same-origin redirect target from a user-supplied `next` value.

    Templates post `{{ request.path }}` back through these forms, but the value
    arrives in the request body and is therefore attacker controlled. Anything
    pointing off-site, or using a scheme we do not expect, falls back.
    """
    candidate = (request.POST.get(param) or request.GET.get(param) or '').strip()
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return _resolve(fallback, extra)


def safe_next(request, fallback, param='next', **extra):
    return redirect(safe_target(request, fallback, param=param, **extra))


def referer_target(request, fallback='/'):
    """Same-origin version of HTTP_REFERER, which is entirely client controlled."""
    referer = request.META.get('HTTP_REFERER') or ''
    if referer and url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return referer
    return fallback