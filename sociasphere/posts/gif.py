import json
import urllib.parse
import urllib.request

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse

from core.ratelimit import rate_limit

TENOR_ENDPOINT = 'https://tenor.googleapis.com/v2/search'
MAX_RESPONSE_BYTES = 512 * 1024
ALLOWED_MEDIA_HOSTS = {'media.tenor.com', 'c.tenor.com'}


def _is_tenor_media(url):
    try:
        parsed = urllib.parse.urlparse(url or '')
    except ValueError:
        return False
    return parsed.scheme == 'https' and parsed.netloc in ALLOWED_MEDIA_HOSTS


@login_required
@rate_limit(20, 60, 'posts:gif_search')
def gif_search(request):
    """Proxy for Tenor search.

    The API key stays on the server. Without one the composer hides the picker,
    so an empty result set is the correct answer rather than an error.
    """
    key = settings.TENOR_API_KEY
    query = (request.GET.get('q') or '').strip()[:60]
    if not key or not query:
        return JsonResponse({'results': []})

    params = urllib.parse.urlencode(
        {
            'q': query,
            'key': key,
            'limit': 12,
            'media_filter': 'gif,mediumgif',
            'client_key': 'sociasphere',
        }
    )

    try:
        with urllib.request.urlopen(
            '%s?%s' % (TENOR_ENDPOINT, params), timeout=5
        ) as response:
            tenor_response = json.loads(
                response.read(MAX_RESPONSE_BYTES).decode('utf-8')
            )
    except Exception:
        return JsonResponse({'results': []})

    results = []
    for item in tenor_response.get('results', []):
        for name, variant in item.get('media_formats', {}).items():
            if name not in ('gif', 'mediumgif'):
                continue
            url = variant.get('url', '')
            if not _is_tenor_media(url):
                continue
            results.append(
                {
                    'id': item.get('id'),
                    'url': url,
                    'preview': url,
                    'description': (item.get('content_description') or '')[:100],
                }
            )
            break

    return JsonResponse({'results': results[:12]})
