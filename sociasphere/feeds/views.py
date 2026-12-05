from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import urlencode

from core.pagination import page as keyset_page
from posts.forms import PostForm

from . import services

PAGE_SIZE = 15


def next_feed_url(view_name, cursor):
    return '%s?%s' % (reverse(view_name), urlencode({'cursor': cursor}))


def _feed_fragment(request, posts, next_url):
    html = ''.join(
        render_to_string(
            'posts/includes/post_card.html', {'post': post}, request=request
        )
        for post in posts
    )
    if next_url:
        html += render_to_string(
            'feeds/_feed_page.html',
            {'posts': [], 'next_url': next_url},
            request=request,
        )
    return html


def _is_htmx(request):
    return request.headers.get('HX-Request') == 'true'


@login_required
def home(request):
    if request.method == 'POST':
        from posts.views import create_post

        return create_post(request)

    posts, next_cursor, has_next = keyset_page(
        services.following_feed(request.user), request.GET.get('cursor'), PAGE_SIZE
    )
    context = {
        'posts': posts,
        'form': PostForm(),
        'next_url': next_feed_url('feeds:home', next_cursor) if next_cursor else '',
        'has_next': has_next,
        'recommended': services.recommended_users(request.user, limit=5),
        'active_feed_mode': 'following',
    }
    if _is_htmx(request):
        return HttpResponse(
            _feed_fragment(request, posts, context['next_url'])
        )
    return render(request, 'feeds/home.html', context)


def explore(request):
    viewer = request.user if request.user.is_authenticated else None
    posts, next_cursor, has_next = services.ranked_feed_page(
        viewer, request.GET.get('cursor'), PAGE_SIZE
    )
    next_url = next_feed_url('feeds:explore', next_cursor) if next_cursor else ''
    context = {
        'posts': posts,
        'next_url': next_url,
        'has_next': has_next,
        'suggestions': services.recommended_users(viewer, limit=5) if viewer else None,
        'active_feed_mode': 'explore',
    }
    if _is_htmx(request):
        return HttpResponse(_feed_fragment(request, posts, next_url))
    return render(request, 'feeds/explore.html', context)


@login_required
def trending(request):
    posts = services.trending_posts(request.user, limit=20)
    return render(request, 'feeds/trending.html', {'posts': posts})


@login_required
def recommended(request):
    profiles = services.recommended_users(request.user, limit=12)
    return render(request, 'feeds/recommended.html', {'profiles': profiles})


@login_required
def personalized(request):
    posts, next_cursor, has_next = services.personalized_feed(
        request.user, cursor=request.GET.get('cursor'), page_size=PAGE_SIZE
    )
    next_url = (
        next_feed_url('feeds:personalized', next_cursor) if next_cursor else ''
    )
    if _is_htmx(request):
        return HttpResponse(_feed_fragment(request, posts, next_url))
    return render(
        request,
        'feeds/personalized.html',
        {
            'posts': posts,
            'next_url': next_url,
            'has_next': has_next,
            'active_feed_mode': 'personalized',
        },
    )
