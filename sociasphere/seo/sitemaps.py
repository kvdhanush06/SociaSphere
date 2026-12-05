from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from accounts.models import Profile
from communities.models import Community
from posts.models import Post

SITEMAP_PAGE_SIZE = 5000


class StaticViewSitemap(Sitemap):
    """Landing pages only. Login and register are deliberately absent: they are
    per-visitor and have nothing for a crawler to index."""

    priority = 0.5
    changefreq = 'daily'

    def items(self):
        return [
            'feeds:explore',
            'communities:directory',
            'discovery:trending_topics',
        ]

    def location(self, item):
        return reverse(item)


class ProfileSitemap(Sitemap):
    priority = 0.7
    changefreq = 'daily'

    def items(self):
        return (
            Profile.objects.filter(is_private=False, suspended_until__isnull=True)
            .select_related('user')
            .order_by('pk')
        )

    def location(self, obj):
        return reverse('accounts:profile', args=[obj.user.username])

    def lastmod(self, obj):
        return obj.date_modified


class CommunitySitemap(Sitemap):
    priority = 0.6
    changefreq = 'daily'

    def items(self):
        return Community.objects.filter(
            visibility=Community.Visibility.PUBLIC
        ).order_by('pk')

    def location(self, obj):
        return reverse('communities:detail', args=[obj.slug])


class PostSitemap(Sitemap):
    priority = 0.6
    changefreq = 'hourly'

    def items(self):
        return Post.objects.filter(
            state=Post.State.PUBLISHED,
            visibility=Post.Visibility.PUBLIC,
            community__isnull=True,
            user__profile__suspended_until__isnull=True,
            user__profile__is_private=False,
        ).select_related('user').order_by('pk')

    def location(self, obj):
        return reverse('posts:detail', args=[obj.pk])

    def lastmod(self, obj):
        return obj.updated_at


# Handing the sitemap a generator means Django paginates through it with the
# paginator protocol, so nothing silently stops at 5000 rows.
sitemaps = {
    'static': StaticViewSitemap,
    'profiles': ProfileSitemap,
    'communities': CommunitySitemap,
    'posts': PostSitemap,
}