import functools
import logging
import threading
import time

from django.core.cache import cache

logger = logging.getLogger('sociasphere.ratelimit')
_local_state = threading.local()


def _fallback_counters():
    if not hasattr(_local_state, 'counters'):
        _local_state.counters = {}
    return _local_state.counters


def _bump_fallback(cache_key, window_seconds):
    """Per-process counter used when the shared cache is unreachable.

    A single process is not a shared limit, so it does not replace Redis, but it
    still stops one worker from being hammered while Redis is down.
    """
    counters = _fallback_counters()
    now = time.monotonic()
    value, expires_at = counters.get(cache_key, (0, now + window_seconds))
    if now >= expires_at:
        value, expires_at = 0, now + window_seconds
    value += 1
    counters[cache_key] = (value, expires_at)
    return value


def allow(key, limit, window_seconds):
    """True while *key* is under *limit* hits per *window_seconds*."""
    cache_key = 'rl:%s' % key
    try:
        current = cache.get(cache_key)
        if current is None:
            cache.set(cache_key, 1, window_seconds)
            return True
        if current >= limit:
            return False
        try:
            cache.incr(cache_key)
        except ValueError:
            # Key expired between the get and the incr.
            cache.set(cache_key, 1, window_seconds)
    except Exception:
        # Redis being down must not take the site with it, but silently allowing
        # everything would turn an outage into an open door, so say so.
        logger.error(
            'cache unavailable, using in-process fallback for %s', key
        )
        return _bump_fallback(cache_key, window_seconds) <= limit
    return True


def count(key, window_seconds):
    """Increment and return the current value for *key*."""
    cache_key = 'rl:%s' % key
    try:
        if cache.get(cache_key) is None:
            cache.set(cache_key, 0, window_seconds)
        return cache.incr(cache_key)
    except Exception:
        return _bump_fallback(cache_key, window_seconds)


def client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


def rate_limit(limit, window_seconds, prefix, per='user', message=None):
    """Reject a view once the caller exceeds *limit* hits per *window_seconds*.

    *per* is 'user', 'ip', or a callable taking the request and returning the
    bucket key. Anonymous users always fall back to their IP address.
    """

    def decorator(view):
        @functools.wraps(view)
        def wrapper(request, *args, **kwargs):
            if per == 'user':
                identity = (
                    request.user.pk if request.user.is_authenticated else client_ip(request)
                )
            elif per == 'ip':
                identity = client_ip(request)
            else:
                identity = per(request)

            if identity is None:
                identity = client_ip(request)

            bucket = '%s:%s' % (prefix, identity)
            if not allow(bucket, limit=limit, window_seconds=window_seconds):
                from .middleware import rate_limited_response

                return rate_limited_response(
                    request, message or 'Too many requests. Give it a moment.'
                )
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
