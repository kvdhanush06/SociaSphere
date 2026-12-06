from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Profile
from core.ratelimit import rate_limit
from core.redirects import safe_next

from . import services
from .models import CloseFriend, Follow, FollowRequest, Mute, Restrict

ACTION_MESSAGES = {
    'following': 'You are now following @{username}.',
    'requested': 'Follow request sent to @{username}.',
    'self': "You can't do that to your own account.",
    'blocked': 'You cannot follow @{username}.',
    'exists': '@{username} is not accepting follow requests right now.',
    'unfollowed': 'Unfollowed @{username}.',
    'muted': 'Muted @{username}.',
    'unmuted': 'Unmuted @{username}.',
    'restricted': 'Restricted @{username}.',
    'unrestricted': 'Removed the restriction on @{username}.',
    'added': '@{username} was added to your close friends.',
    'removed': '@{username} was removed from your close friends.',
}


def _target(pk):
    return get_object_or_404(
        Profile.objects.select_related('user'), user_id=pk
    ).user


def _flash(request, key, username):
    text = ACTION_MESSAGES.get(key)
    if text:
        messages.success(request, text.format(username=username))


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:follow')
def follow_view(request, pk):
    target = _target(pk)
    action_result = services.follow(request.user, target)
    _flash(request, action_result, target.username)

    if action_result == 'requested':
        from notifications.services import notify

        notify(
            recipient=target,
            actor=request.user,
            verb='follow_request',
            target=request.user,
            url=('accounts:profile', {'username': request.user.username}),
        )
    elif action_result == 'following':
        from notifications.services import notify

        notify(
            recipient=target,
            actor=request.user,
            verb='follow',
            target=request.user,
            url=('accounts:profile', {'username': request.user.username}),
        )
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:unfollow')
def unfollow_view(request, pk):
    target = _target(pk)
    services.unfollow(request.user, target)
    _flash(request, 'unfollowed', target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:block')
def block_view(request, pk):
    target = _target(pk)
    services.block(request.user, target)
    _flash(request, 'blocked', target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:block')
def unblock_view(request, pk):
    target = _target(pk)
    services.unblock(request.user, target)
    messages.success(request, 'Unblocked @%s.' % target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:mute')
def mute_view(request, pk):
    target = _target(pk)
    _flash(request, services.mute(request.user, target), target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:mute')
def unmute_view(request, pk):
    target = _target(pk)
    services.unmute(request.user, target)
    _flash(request, 'unmuted', target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:restrict')
def restrict_view(request, pk):
    target = _target(pk)
    _flash(request, services.restrict(request.user, target), target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:restrict')
def unrestrict_view(request, pk):
    target = _target(pk)
    services.unrestrict(request.user, target)
    _flash(request, 'unrestricted', target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:close_friend')
def close_friend_add_view(request, pk):
    target = _target(pk)
    _flash(request, services.add_close_friend(request.user, target), target.username)
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:close_friend')
def close_friend_remove_view(request, pk):
    target = _target(pk)
    _flash(
        request,
        services.remove_close_friend(request.user, target),
        target.username,
    )
    return safe_next(request, 'feeds:home')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:follow_request')
def accept_request_view(request, pk):
    if services.accept_follow_request(request.user, pk):
        from notifications.services import notify

        follow_request = FollowRequest.objects.select_related('requester').get(id=pk)
        notify(
            recipient=follow_request.requester,
            actor=request.user,
            verb='follow_accept',
            target=request.user,
            url=('accounts:profile', {'username': request.user.username}),
        )
        messages.success(request, 'Follow request accepted.')
    else:
        messages.error(request, 'That request is no longer pending.')
    return safe_next(request, 'graphs:requests')


@login_required
@require_POST
@rate_limit(60, 300, 'graphs:follow_request')
def decline_request_view(request, pk):
    if services.decline_follow_request(request.user, pk):
        messages.success(request, 'Follow request declined.')
    return safe_next(request, 'graphs:requests')


@login_required
def requests_page(request):
    pending = (
        FollowRequest.objects.filter(
            target=request.user, status=FollowRequest.Status.PENDING
        )
        .select_related('requester', 'requester__profile')
        .order_by('-created_at')
    )
    return render(request, 'graphs/requests.html', {'requests': pending})


@login_required
def relationships_page(request):
    """Blocked, muted, restricted and close-friend lists, with removal actions."""
    viewer = request.user
    blocked = (
        Block.objects.filter(blocker=viewer)
        .select_related('blocked', 'blocked__profile')
        .order_by('-created_at')
    )
    muted = (
        Mute.objects.filter(muter=viewer)
        .select_related('muted', 'muted__profile')
        .order_by('-created_at')
    )
    restricted = (
        Restrict.objects.filter(restrictor=viewer)
        .select_related('restricted', 'restricted__profile')
        .order_by('-created_at')
    )
    close_friends = (
        CloseFriend.objects.filter(owner=viewer)
        .select_related('friend', 'friend__profile')
        .order_by('-created_at')
    )
    return render(
        request,
        'graphs/relationships.html',
        {
            'blocked': blocked,
            'muted': muted,
            'restricted': restricted,
            'close_friends': close_friends,
            'follow_edges': Follow.objects.filter(follower=viewer)
            .select_related('following', 'following__profile')
            .order_by('-created_at')[:200],
        },
    )
