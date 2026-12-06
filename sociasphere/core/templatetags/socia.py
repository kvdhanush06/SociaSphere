from urllib.parse import urlparse

from django import template
from django.utils import timezone

from core.rendering import render_body

register = template.Library()


@register.filter
def safe_http_url(value):
    """Return *value* only when it is a plain http(s) URL.

    Profile links are free text, and a link with a javascript: or credential
    bearing scheme in an href is enough to run script in the site's origin.
    """
    if not isinstance(value, str):
        return ''
    value = value.strip()
    if not value:
        return ''
    try:
        parsed = urlparse(value)
    except ValueError:
        return ''
    if parsed.scheme.lower() not in {'http', 'https'} or not parsed.netloc:
        return ''
    if parsed.username or parsed.password:
        return ''
    return value


@register.filter
def rich_body(value):
    return render_body(value or '')


@register.filter
def timeago(value):
    if not value:
        return ''
    now = timezone.now()
    if value > now:
        value = now
    seconds = int((now - value).total_seconds())
    if seconds < 60:
        return 'just now'
    minutes = seconds // 60
    if minutes < 60:
        return '%dm' % minutes
    hours = minutes // 60
    if hours < 24:
        return '%dh' % hours
    days = hours // 24
    if days < 7:
        return '%dd' % days
    weeks = days // 7
    if weeks < 5:
        return '%dw' % weeks
    months = days // 30
    if months < 12:
        return '%dmo' % months
    return '%dy' % (days // 365)


@register.simple_tag
def avatar_url(user):
    try:
        image = user.profile.profile_image
    except (AttributeError, TypeError):
        image = None
    return image.url if image else '/static/images/default_profile_pic.png'


@register.filter
def get_item(mapping, key):
    """Dictionary lookup from a template, for optional context values."""
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def add_class(field, css):
    existing_classes = field.field.widget.attrs.get('class', '')
    return field.as_widget(attrs={'class': '%s %s' % (existing_classes, css)})
