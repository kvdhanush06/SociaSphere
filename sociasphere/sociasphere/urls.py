from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.generic import RedirectView

from seo.sitemaps import sitemaps
from seo.views import robots_txt

urlpatterns = [
    path('admin/', admin.site.urls),
    path('healthz/', include('core.health_urls')),
    # Discovery first: its own URLs live under /communities/suggested/, and the
    # communities app has a catch-all <slug>/ route that would otherwise claim
    # it and 404.
    path('', include('discovery.urls')),
    path('', include('feeds.urls')),
    path('', include('accounts.urls')),
    path('posts/', include('posts.urls')),
    path('', include('graphs.urls')),
    path('notifications/', include('notifications.urls')),
    path('messages/', include('messaging.urls')),
    path('communities/', include('communities.urls')),
    path('moderation/', include('moderation.urls')),
    path('settings/privacy/', include('privacy.urls')),
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='sitemap'),
    path('robots.txt', robots_txt, name='robots'),
    # Pre-refactor bookmarks. Kept as permanent redirects so old links and any
    # search result pointing at them still land somewhere sensible.
    path('profile_list/', RedirectView.as_view(pattern_name='discovery:search', permanent=True)),
    path(
        'search_user/',
        RedirectView.as_view(pattern_name='discovery:search', permanent=True),
    ),
    path(
        'search/',
        RedirectView.as_view(pattern_name='discovery:search', permanent=True),
    ),
    path('home/', RedirectView.as_view(pattern_name='feeds:home', permanent=True)),
]

# Django only serves MEDIA when DEBUG is on. Left on outside development, any
# uploaded .html would be served from this origin and run as a script.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
