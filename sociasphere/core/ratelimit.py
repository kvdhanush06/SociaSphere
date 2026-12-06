import functools
import ipaddress
import logging
import threading
import time

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger('sociasphere.ratelimit')
_local_state = threading.local()
FALLBACK_COUNTER_LIMIT = 4096
FALLBACK_PRUNE_INTERVAL = 64


def _fallback_counters():
    if not hasattr(_local_state, 'counters'):
        _local_state.counters = {}
        _local_state.counter_calls = 0
    return _local_state.counters


def _bump_fallback(cache_key, window_seconds):
    """Per-process counter used when the shared cache is unreachable.

    A single process is not a shared limit, so it does not replace Redis, but it
    still stops one worker from being hammered while Redis is down.
    """
    counters = _fallback_counters()
    now = time.monotonic()
    _local_state.counter_calls += 1
    if _local_state.counter_calls % FALLBACK_PRUNE_INTERVAL == 0:
        counters = {
            key: entry for key, entry in counters.items() if entry[1] > now
        }
        _local_state.counters = counters

    value, expires_at = counters.get(cache_key, (0, now + window_seconds))
    if now >= expires_at:
        value, expires_at = 0, now + window_seconds
    elif cache_key not in counters and len(counters) >= FALLBACK_COUNTER_LIMIT:
        oldest_key = min(counters, key=lambda key: counters[key][1])
        del counters[oldest_key]
    value += 1
    counters[cache_key] = (value, expires_at)
    return value


def allow(key, limit, window_seconds):
    """True while *key* is under *limit* hits per *window_seconds*."""
    cache_key = 'rl:%s' % key
    try:
        return _increment_cache(cache_key, window_seconds) <= limit
    except Exception:
        # Redis being down must not take the site with it, but silently allowing
        # everything would turn an outage into an open door, so say so.
        logger.error(
            'cache unavailable, using in-process fallback for %s', key
        )
        return _bump_fallback(cache_key, window_seconds) <= limit


def _increment_cache(cache_key, window_seconds):
    if cache.add(cache_key, 1, window_seconds):
        return 1
    try:
        return cache.incr(cache_key)
    except ValueError:
        # The key expired between add and incr. Recreate it atomically.
        if cache.add(cache_key, 1, window_seconds):
            return 1
        return cache.incr(cache_key)


def count(key, window_seconds):
    """Increment and return the current value for *key*."""
    cache_key = 'rl:%s' % key
    try:
        return _increment_cache(cache_key, window_seconds)
    except Exception:
        return _bump_fallback(cache_key, window_seconds)


def client_ip(request):
    remote_address = request.META.get('REMOTE_ADDR', '')
    try:
        remote_ip = ipaddress.ip_address(remote_address)
    except ValueError:
        return 'unknown'

    trusted_proxies = []
    for configured_proxy in getattr(settings, 'RATELIMIT_TRUSTED_PROXIES', []):
        try:
            trusted_proxies.append(ipaddress.ip_network(configured_proxy, strict=False))
        except ValueError:
            logger.error('invalid trusted proxy network in RATELIMIT_TRUSTED_PROXIES')
            return str(remote_ip)

    if not any(remote_ip in network for network in trusted_proxies):
        return str(remote_ip)

    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if not forwarded:
        return str(remote_ip)
    try:
        chain = [ipaddress.ip_address(value.strip()) for value in forwarded.split(',')]
    except ValueError:
        return str(remote_ip)

    chain.append(remote_ip)
    while len(chain) > 1 and any(chain[-1] in network for network in trusted_proxies):
        chain.pop()
    return str(chain[-1])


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
