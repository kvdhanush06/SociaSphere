import hashlib
import re

from django.core.cache import cache

LINK_RE = re.compile(r'https?://', re.IGNORECASE)
DUP_WINDOW_SECONDS = 60 * 60 * 6
MAX_TRACKED_BODIES = 8
LINK_FLOOD_THRESHOLD = 4


def is_likely_spam(user_id, text):
    """True when *text* trips the link-flood or duplicate-content heuristic.

    Kept deliberately blunt. Nothing is hidden on this signal; it only files a
    report so a human decides.
    """
    if not text or not text.strip():
        return False

    if len(LINK_RE.findall(text)) >= LINK_FLOOD_THRESHOLD:
        return True

    digest = hashlib.sha256(' '.join(text.lower().split()).encode()).hexdigest()
    key = 'spam:dup:%s' % user_id

    try:
        seen = cache.get(key) or []
        if digest in seen:
            return True
        cache.set(key, ([digest] + seen)[:MAX_TRACKED_BODIES], DUP_WINDOW_SECONDS)
    except Exception:
        # A cache outage should not turn every post into a report.
        return False
    return False