from django.db.models import Q
from django.utils.dateparse import parse_datetime

# ISO timestamps contain colons, so the separator has to be something a
# timestamp cannot produce.
SEPARATOR = '~'


def encode_cursor(created_at, pk):
    return '%s%s%d' % (created_at.isoformat(), SEPARATOR, int(pk))


def decode_cursor(cursor):
    """Return ``(datetime, pk)`` for a cursor, or ``None`` if it is unusable."""
    if not cursor:
        return None
    created_raw, _, pk_raw = str(cursor).rpartition(SEPARATOR)
    if not created_raw:
        return None
    created_at = parse_datetime(created_raw)
    if created_at is None:
        return None
    try:
        return created_at, int(pk_raw)
    except (TypeError, ValueError):
        return None


def cursor_filter(queryset, cursor, time_field='created_at'):
    """Narrow a ``-created_at, -id`` ordered queryset to the rows after *cursor*."""
    parsed = decode_cursor(cursor)
    if parsed is None:
        return queryset

    created_at, pk = parsed
    return queryset.filter(
        Q(**{'%s__lt' % time_field: created_at})
        | Q(**{time_field: created_at, 'id__lt': pk})
    )


def page(queryset, cursor, page_size):
    """Return ``(items, next_cursor, has_next)`` for a keyset-paginated queryset.

    The queryset must already be ordered by ``-created_at, -id``.
    """
    items = list(cursor_filter(queryset, cursor)[: page_size + 1])
    has_next = len(items) > page_size
    if has_next:
        items = items[:page_size]
    next_cursor = None
    if has_next and items:
        next_cursor = encode_cursor(items[-1].created_at, items[-1].id)
    return items, next_cursor, has_next