from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.pagination import page as keyset_page
from core.ratelimit import rate_limit
from core.redirects import safe_next
from posts.models import Post

from . import services
from .forms import (
    CommunityEventForm,
    CommunityForm,
    CommunityResourceForm,
    CommunityRuleForm,
)
from .models import (
    Community,
    CommunityEvent,
    CommunityMember,
    CommunityModAction,
    CommunityResource,
    CommunityRule,
)

TABS = ('feed', 'rules', 'events', 'resources', 'members')
COMMUNITY_TABS = (
    ('feed', 'Feed'),
    ('rules', 'Rules'),
    ('events', 'Events'),
    ('resources', 'Resources'),
    ('members', 'Members'),
)


def _community_or_404(slug):
    return get_object_or_404(Community, slug=slug)



def directory(request):
    query = (request.GET.get('q') or '').strip()[:60]

    # Private communities are not listed here. They are not in the search index
    # either, and putting them in a directory that anonymous visitors can page
    # through defeats the setting.
    communities = Community.objects.filter(visibility=Community.Visibility.PUBLIC)
    if query:
        communities = communities.filter(name__icontains=query)
    communities = communities.select_related('created_by').order_by(
        '-member_count', 'name'
    )[:60]

    mine = []
    if request.user.is_authenticated:
        mine = list(
            CommunityMember.objects.filter(
                user=request.user, community__visibility=Community.Visibility.PRIVATE
            )
            .select_related('community')
            .values_list('community', flat=True)
        )

    return render(
        request,
        'communities/directory.html',
        {'communities': communities, 'query': query, 'my_communities': mine},
    )


def community_detail(request, slug):
    community = _community_or_404(slug)
    if not services.can_view(request.user, community):
        # The name is not echoed back. A 403 carrying the community's name is
        # enough to enumerate private communities one slug at a time.
        return render(request, 'communities/private.html', status=404)

    tab = request.GET.get('tab', 'feed')
    if tab not in TABS:
        tab = 'feed'

    record = (
        services.membership(request.user, community)
        if request.user.is_authenticated
        else None
    )
    context = {
        'community': community,
        'tab': tab,
        'my_role': record.role if record else None,
        'community_tabs': COMMUNITY_TABS,
        'community_roles': CommunityMember.Role.choices,
    }

    if tab == 'rules':
        context['rules'] = community.rules.all()
    elif tab == 'events':
        context['events'] = community.events.select_related('created_by')
    elif tab == 'resources':
        context['resources'] = community.resources.select_related('added_by')
    elif tab == 'members':
        context['members'] = community.memberships.select_related(
            'user', 'user__profile'
        ).order_by('role', '-joined_at')[:200]
        if services.is_moderator(request.user, community):
            context['join_requests'] = community.join_requests.select_related(
                'user', 'user__profile'
            )
            context['mod_log'] = community.mod_actions.select_related(
                'moderator', 'target_user'
            )[:50]
    else:
        from feeds.services import community_feed
        from feeds.views import next_feed_url

        viewer = request.user if request.user.is_authenticated else None
        queryset = community_feed(community, viewer)
        posts, next_cursor, has_next = keyset_page(
            queryset, request.GET.get('cursor'), 15
        )
        context['posts'] = posts
        context['next_url'] = (
            next_feed_url('communities:detail', next_cursor) if next_cursor else ''
        )

    if community.is_public:
        from seo.views import community_meta

        context['meta'] = community_meta(community, request)

    return render(request, 'communities/detail.html', context)


@login_required
@rate_limit(10, 3600, 'communities:create')
def create_community(request):
    form = CommunityForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        community = form.save(commit=False)
        community.created_by = request.user
        community.slug = services.unique_slug(form.cleaned_data['name'])
        community.save()
        CommunityMember.objects.create(
            community=community,
            user=request.user,
            role=CommunityMember.Role.OWNER,
        )
        services.recount(community)
        messages.success(request, 'Community created.')
        return redirect('communities:detail', slug=community.slug)
    return render(request, 'communities/create.html', {'form': form})


@login_required
@require_POST
@rate_limit(30, 300, 'communities:edit')
def edit_community(request, slug):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    form = CommunityForm(
        request.POST or None, request.FILES or None, instance=community
    )
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Community updated.')
        return redirect('communities:detail', slug=slug)
    return render(request, 'communities/create.html', {'form': form, 'community': community})


@login_required
@require_POST
@rate_limit(20, 300, 'communities:join')
def join_community(request, slug):
    community = _community_or_404(slug)
    result = services.join(request.user, community)
    if result == 'joined':
        messages.success(request, 'You joined %s.' % community.name)
    elif result == 'requested':
        messages.info(request, 'Request sent. A moderator will review it.')
    elif result == 'banned':
        messages.error(request, 'You are not able to join this community.')
    else:
        messages.error(request, 'That request could not be completed.')
    return safe_next(request, ('communities:detail', {'slug': slug}))


@login_required
@require_POST
@rate_limit(20, 300, 'communities:invite')
def invite_member(request, slug):
    community = _community_or_404(slug)
    username = (request.POST.get('username') or '').strip().lstrip('@')
    invitee = User.objects.filter(username__iexact=username).first()
    if invitee is None:
        messages.error(request, 'That request could not be completed.')
        return redirect('communities:detail', slug=slug)

    result = services.invite(request.user, community, invitee)
    if result == 'forbidden':
        raise PermissionDenied
    if result == 'invited':
        messages.success(request, 'Invitation sent.')
    else:
        messages.error(request, 'That request could not be completed.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 300, 'communities:join_request')
def approve_join_request(request, slug, pk):
    community = _community_or_404(slug)
    user = User.objects.filter(pk=pk).first()
    if user is None:
        return redirect('communities:detail', slug=slug)

    result = services.approve_join_request(request.user, community, user)
    if result == 'forbidden':
        raise PermissionDenied
    if result == 'approved':
        messages.success(request, '@%s approved.' % user.username)
    else:
        messages.error(request, 'That request is no longer pending.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 300, 'communities:join_request')
def decline_join_request(request, slug, pk):
    community = _community_or_404(slug)
    user = User.objects.filter(pk=pk).first()
    if user is None:
        return redirect('communities:detail', slug=slug)

    result = services.decline_join_request(request.user, community, user)
    if result == 'forbidden':
        raise PermissionDenied
    messages.success(request, 'Request declined.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(20, 300, 'communities:leave')
def leave_community(request, slug):
    community = _community_or_404(slug)
    result = services.leave(request.user, community)
    if result == 'last_owner':
        messages.error(
            request,
            'Hand ownership to somebody else before you leave, or delete the '
            'community instead.',
        )
        return redirect('communities:detail', slug=slug)

    messages.success(request, 'You left %s.' % community.name)
    return redirect('communities:directory')


@login_required
@require_POST
@rate_limit(30, 300, 'communities:role')
def set_member_role(request, slug, pk):
    community = _community_or_404(slug)
    user = User.objects.filter(pk=pk).first()
    if user is None:
        return redirect('communities:detail', slug=slug)

    result = services.set_role(
        request.user, community, user, request.POST.get('role', '')
    )
    if result == 'forbidden':
        raise PermissionDenied

    if result == 'updated':
        messages.success(request, '@%s is now %s.' % (user.username, request.POST['role']))
    elif result == 'last_owner':
        messages.error(request, 'A community needs at least one owner.')
    elif result == 'not_a_member':
        messages.error(request, 'That person is not a member here.')
    else:
        messages.error(request, 'That role is not valid.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 300, 'communities:moderate')
def remove_member(request, slug, pk):
    community = _community_or_404(slug)
    user = User.objects.filter(pk=pk).first()
    if user is None:
        return redirect('communities:detail', slug=slug)

    result = services.remove_member(
        request.user,
        community,
        user,
        ban=request.POST.get('ban') == '1',
        reason=request.POST.get('reason', ''),
    )
    if result == 'forbidden':
        raise PermissionDenied
    if result in ('removed', 'banned'):
        messages.success(request, '@%s was removed.' % user.username)
    elif result == 'last_owner':
        messages.error(request, 'A community needs at least one owner.')
    else:
        messages.error(request, 'That request could not be completed.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(60, 300, 'communities:moderate')
def remove_post(request, slug, pk):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    post = get_object_or_404(Post, pk=pk, community=community)
    post.state = Post.State.REMOVED
    post.save(update_fields=['state', 'updated_at'])
    services.log_action(
        community,
        request.user,
        CommunityModAction.Kind.REMOVE_POST,
        target_user=post.user,
        target_id=post.pk,
        detail='Removed a community post.',
    )
    services.recount(community)
    messages.success(request, 'Post removed.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 3600, 'communities:rules')
def add_rule(request, slug):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    form = CommunityRuleForm(request.POST)
    if form.is_valid():
        rule = form.save(commit=False)
        rule.community = community
        rule.ordinal = community.rules.count() + 1
        rule.save()
        messages.success(request, 'Rule added.')
    else:
        messages.error(request, ' '.join(form.errors.get('text', ['Could not save.'])))
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(60, 3600, 'communities:rules')
def delete_rule(request, slug, pk):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied
    CommunityRule.objects.filter(pk=pk, community=community).delete()
    messages.success(request, 'Rule removed.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 3600, 'communities:events')
def add_event(request, slug):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    form = CommunityEventForm(request.POST)
    if form.is_valid():
        event = form.save(commit=False)
        event.community = community
        event.created_by = request.user
        event.save()
        messages.success(request, 'Event scheduled.')
    else:
        messages.error(request, ' '.join(form.errors.as_text().split()))
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 3600, 'communities:events')
def delete_event(request, slug, pk):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied
    CommunityEvent.objects.filter(pk=pk, community=community).delete()
    messages.success(request, 'Event deleted.')
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 3600, 'communities:resources')
def add_resource(request, slug):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    form = CommunityResourceForm(request.POST)
    if form.is_valid():
        resource = form.save(commit=False)
        resource.community = community
        resource.added_by = request.user
        resource.save()
        messages.success(request, 'Resource added.')
    else:
        messages.error(request, ' '.join(form.errors.as_text().split()))
    return redirect('communities:detail', slug=slug)


@login_required
@require_POST
@rate_limit(30, 3600, 'communities:resources')
def delete_resource(request, slug, pk):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied
    CommunityResource.objects.filter(pk=pk, community=community).delete()
    messages.success(request, 'Resource removed.')
    return redirect('communities:detail', slug=slug)


@login_required
def edit_event(request, slug, pk):
    community = _community_or_404(slug)
    if not services.is_moderator(request.user, community):
        raise PermissionDenied

    event = get_object_or_404(CommunityEvent, pk=pk, community=community)
    form = CommunityEventForm(request.POST or None, instance=event)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Event updated.')
        return redirect('communities:detail', slug=slug)
    return render(
        request,
        'communities/edit_event.html',
        {'community': community, 'form': form, 'event': event},
    )