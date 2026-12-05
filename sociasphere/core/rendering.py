import re
import uuid
from html import escape, unescape
from urllib.parse import urlparse

from django.utils.safestring import mark_safe

CODE_FENCE_RE = re.compile(r"```([a-zA-Z0-9_+#-]*)\n?(.*?)```", re.DOTALL)
URL_RE = re.compile(r"(?<![\w@/])(https?://[^\s<>\"']+)", re.IGNORECASE)
MENTION_RE = re.compile(r"(?<![\w@])@([a-zA-Z0-9_.]{1,30})")
HASHTAG_RE = re.compile(r"(?<![\w&#])#([a-zA-Z0-9_]{1,50})")
INLINE_CODE_RE = re.compile(r"`([^`\n]{1,200})`")
BOLD_RE = re.compile(r"\*\*([^*\n]{1,200})\*\*")
ITALIC_RE = re.compile(r"(?<![\w*])\*([^*\n]{1,200})\*(?![\w*])")
BLOCKQUOTE_RE = re.compile(r"(?m)^&gt; ?(.*)$")
TAG_RE = re.compile(r"(<[^>]*>)")

MAX_URL_DISPLAY = 48
TRAILING_PUNCTUATION = ".,;:!?)"
MAX_MENTIONS_PER_POST = 10


def parse_mentions(text):
    """Usernames mentioned in *text*, lowercased."""
    found = [m.group(1).lower() for m in MENTION_RE.finditer(text or '')]
    # Preserve order, drop repeats, cap the count so one post cannot fan out
    # into hundreds of notifications.
    return list(dict.fromkeys(found))[:MAX_MENTIONS_PER_POST]


def parse_hashtags(text):
    """Hashtags used in *text*, lowercased."""
    found = [m.group(1).lower() for m in HASHTAG_RE.finditer(text or '')]
    return list(dict.fromkeys(found))[:MAX_MENTIONS_PER_POST]


def _is_safe_url(url):
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in ('http', 'https') and bool(parsed.netloc)


def _linkify_outside_tags(escaped_text):
    """Turn bare URLs into anchors, skipping anything already inside a tag."""

    def linkify_segment(segment):
        def repl(match):
            matched = match.group(1)
            raw = unescape(matched)
            trimmed = raw.rstrip(TRAILING_PUNCTUATION + "']}")
            trailing = matched[len(matched) - len(unescape(trimmed)):]
            if not _is_safe_url(trimmed):
                return matched
            display = (
                trimmed
                if len(trimmed) <= MAX_URL_DISPLAY
                else trimmed[: MAX_URL_DISPLAY - 1] + '…'
            )
            return (
                '<a href="%s" target="_blank" rel="noopener noreferrer nofollow">%s</a>%s'
                % (escape(trimmed), escape(display), escape(trailing))
            )

        return URL_RE.sub(repl, segment)

    return ''.join(
        part if TAG_RE.fullmatch(part) else linkify_segment(part)
        for part in TAG_RE.split(escaped_text)
    )


def render_body(text, mention_url='/users/{username}/', tag_url='/tag/{tag}/'):
    """Render raw user text as HTML that cannot execute.

    Everything is escaped before any markup is generated, and only the tags
    built here end up in the output. Code fences are lifted out first so their
    contents stay literal.
    """
    if not text:
        return ''

    text = text.replace('\r\n', '\n').replace('\r', '\n')

    # The fence marker carries a per-call token. Without it, a post whose body
    # literally contains the marker would index into an empty fence list.
    marker = '\x00FENCE_%s_' % uuid.uuid4().hex
    fences = []

    def stash(match):
        lang = escape(match.group(1) or '')
        body = escape(match.group(2).rstrip('\n'))
        cls = ' class="language-%s"' % lang if lang else ''
        fences.append('<pre><code%s>%s</code></pre>' % (cls, body))
        return '%s%d\x00' % (marker, len(fences) - 1)

    text = CODE_FENCE_RE.sub(stash, text)

    rendered = escape(text)
    rendered = INLINE_CODE_RE.sub(r'<code>\1</code>', rendered)
    rendered = MENTION_RE.sub(
        lambda m: '<a class="mention" href="%s">@%s</a>'
        % (escape(mention_url.format(username=m.group(1).lower())), m.group(1)),
        rendered,
    )
    rendered = HASHTAG_RE.sub(
        lambda m: '<a class="hashtag" href="%s">#%s</a>'
        % (escape(tag_url.format(tag=m.group(1).lower())), m.group(1)),
        rendered,
    )
    rendered = BOLD_RE.sub(r'<strong>\1</strong>', rendered)
    rendered = ITALIC_RE.sub(r'<em>\1</em>', rendered)
    rendered = BLOCKQUOTE_RE.sub(r'<blockquote>\1</blockquote>', rendered)
    rendered = _linkify_outside_tags(rendered)

    pattern = re.compile(re.escape(marker) + r'(\d+)\x00')
    out = []
    position = 0
    for match in pattern.finditer(rendered):
        out.append(rendered[position : match.start()].replace('\n', '<br>'))
        index = int(match.group(1))
        out.append(fences[index] if 0 <= index < len(fences) else '')
        position = match.end()
    out.append(rendered[position:].replace('\n', '<br>'))
    return mark_safe(''.join(out))