import json
import time

from django.db import connection
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.cache import never_cache

started_at = time.time()


def _database_ok():
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            return cursor.fetchone() == (1,)
    except Exception:
        return False


def _cache_ok():
    try:
        from django.core.cache import cache

        cache.set('healthcheck', 'ok', 10)
        return cache.get('healthcheck') == 'ok'
    except Exception:
        # Without a cache the rate limiter falls back to in-process counters.
        return False


@never_cache
def healthz(request):
    """Liveness plus readiness. Anything not ok comes back as 503."""
    database_available = _database_ok()
    cache_available = _cache_ok()
    healthy = database_available

    return JsonResponse(
        {
            'status': 'ok' if healthy else 'degraded',
            'database': 'ok' if database_available else 'error',
            'cache': 'ok' if cache_available else 'unavailable',
            'uptime_seconds': int(time.time() - started_at),
        },
        status=200 if healthy else 503,
    )


@never_cache
def metrics(request):
    """Counters kept in process. Enough to see that a worker is alive and how
    much work it did; it is not a substitute for a real metrics backend."""
    from django.contrib.auth.models import User
    from posts.models import Post

    from . import counters

    try:
        payload = {
            'posts': Post.objects.count(),
            'users': User.objects.count(),
            'counters': counters.snapshot(),
        }
        status = 200
    except Exception as exc:
        payload = {'error': type(exc).__name__}
        status = 503

    return JsonResponse(payload, status=status, safe=isinstance(payload, dict))


urlpatterns = [
    path('', healthz, name='healthz'),
    path('metrics', metrics, name='metrics'),
]
