import json

from django.conf import settings
from django.http import HttpResponse
from django.utils.safestring import mark_safe
from django.views.decorators.cache import cache_control

BASE_DISALLOW = (
    '/admin/',
    '/moderation/',
    '/search/',
    '/explore/',
    '/notifications/',
    '/messages/',
    '/settings/',
    '/requests/',
    '/relationships/',
    '/posts/create/',
    '/posts/drafts/',
    '/tags/trending/',
    '/follow/',
    '/unfollow/',
    '/block/',
    '/unblock/',
    '/mute/',
    '/unmute/',
    '/restrict/',
    '/unrestrict/',
    '/close-friends/',
    '/login/',
    '/logout/',
    '/register/',
    '/password_reset/',
    '/password_change/',
    '/report/',
    '/communities/new/',
)

# Private profiles and communities must not be indexable. The noindex meta tag
# is the control that actually works; robots.txt only asks, and it also puts
# the list of private usernames in a file anybody can fetch.
NOINDEX_TEMPLATE = (
    '<meta name="robots" content="noindex, nofollow">\n'
    '<meta name="googlebot" content="noindex, nofollow">\n'
)


@cache_control(max_age=3600, public=True)
def robots_txt(request):
    lines = ['User-agent: *', 'Allow: /']
    lines.extend('Disallow: %s' % path for path in BASE_DISALLOW)
    lines.append('')
    lines.append('Sitemap: %s/sitemap.xml' % settings.SITE_URL)
    lines.append('')
    return HttpResponse('\n'.join(lines), content_type='text/plain')


def _json_ld(payload):
    """Serialise structured data for a <script> block.

    Django escapes double quotes to &quot;, which a JSON parser reads as a
    syntax error, so the value has to be marked safe. That is only sound
    because every character that could close the script element is escaped
    first, and '<', '>' and '&' are the only three that can.
    """
    if payload is None:
        return ''
    encoded = (
        json.dumps(payload, ensure_ascii=False)
        .replace('<', '\\u003c')
        .replace('>', '\\u003e')
        .replace('&', '\\u0026')
    )
    return mark_safe(encoded)


def post_meta(post, request):
    canonical = '%s/posts/%s/' % (settings.SITE_URL, post.pk)

    image = None
    first_image = post.images.first()
    if first_image is not None:
        image = request.build_absolute_uri(first_image.image.url)
    else:
        profile_image = getattr(post.user.profile, 'profile_image', None)
        if profile_image:
            image = request.build_absolute_uri(profile_image.url)

    excerpt = (post.body or '')[:200]
    return {
        'canonical': canonical,
        'og_type': 'article',
        'title': 'Post by @%s' % post.user.username,
        'description': excerpt,
        'image': image,
        # Exact counts are published in structured data, which turns them into
        # a leaderboard. Only the published total goes out.
        'json_ld': _json_ld(
            {
                '@context': 'https://schema.org',
                '@type': 'SocialMediaPosting',
                'headline': 'Post by @%s' % post.user.username,
                'text': post.body,
                'datePublished': post.created_at.isoformat(),
                'dateModified': (
                    post.edited_at.isoformat() if post.edited_at else post.created_at.isoformat()
                ),
                'author': {
                    '@type': 'Person',
                    'name': post.user.username,
                    'url': '%s/users/%s/' % (settings.SITE_URL, post.user.username),
                },
                'interactionStatistic': [
                    {
                        '@type': 'InteractionCounter',
                        'interactionType': 'https://schema.org/LikeAction',
                        'userInteractionCount': post.like_count,
                    },
                    {
                        '@type': 'InteractionCounter',
                        'interactionType': 'https://schema.org/CommentAction',
                        'userInteractionCount': post.comment_count,
                    },
                ],
            }
        ),
    }


def profile_meta(profile, request):
    canonical = '%s/users/%s/' % (settings.SITE_URL, profile.user.username)
    image = None
    if profile.profile_image:
        image = request.build_absolute_uri(profile.profile_image.url)

    bio = (profile.profile_bio or '')[:200]
    return {
        'canonical': canonical,
        'og_type': 'profile',
        'title': '%s (@%s)' % (profile.user.get_full_name() or profile.user.username,
                               profile.user.username),
        'description': bio,
        'image': image,
        'json_ld': _json_ld(
            {
                '@context': 'https://schema.org',
                '@type': 'Person',
                'name': profile.user.get_full_name() or profile.user.username,
                'alternateName': '@%s' % profile.user.username,
                'url': canonical,
                'description': bio,
                'image': image,
                'memberSince': profile.user.date_joined.strftime('%Y-%m'),
            }
        ),
    }


def community_meta(community, request):
    canonical = '%s/communities/%s/' % (settings.SITE_URL, community.slug)
    image = None
    if community.cover_image:
        image = request.build_absolute_uri(community.cover_image.url)
    elif community.avatar:
        image = request.build_absolute_uri(community.avatar.url)

    description = (community.description or '')[:200]
    return {
        'canonical': canonical,
        'og_type': 'website',
        'title': '%s on %s' % (community.name, settings.SITE_NAME),
        'description': description,
        'image': image,
        'json_ld': _json_ld(
            {
                '@context': 'https://schema.org',
                '@type': 'Organization',
                'name': community.name,
                'url': canonical,
                'description': description,
                'image': image,
                'memberOf': {
                    '@type': 'Organization',
                    'name': settings.SITE_NAME,
                    'url': settings.SITE_URL,
                },
            }
        ),
    }


def hashtag_meta(tag, request):
    canonical = '%s/tag/%s/' % (settings.SITE_URL, tag)
    return {
        'canonical': canonical,
        'og_type': 'website',
        'title': '#%s on %s' % (tag, settings.SITE_NAME),
        'description': 'Posts tagged #%s on %s.' % (tag, settings.SITE_NAME),
        'image': None,
        'json_ld': _json_ld(
            {
                '@context': 'https://schema.org',
                '@type': 'CollectionPage',
                'name': '#%s' % tag,
                'url': canonical,
            }
        ),
    }