from django.db import transaction
from django.db.models import F, Value
from django.db.models.functions import Greatest
from django.utils import timezone

from core.rendering import parse_hashtags, parse_mentions

from .models import Hashtag, PollOption, PollVote, Post, PostHashtag


def sync_hashtags(post):
    """Reconcile the PostHashtag rows with the hashtags actually in the body."""
    desired_tags = set(parse_hashtags(post.body))
    existing_tags = set(
        post.post_hashtags.values_list('hashtag__name', flat=True)
    )

    for tag_name in desired_tags - existing_tags:
        hashtag, _ = Hashtag.objects.get_or_create(name=tag_name)
        PostHashtag.objects.get_or_create(post=post, hashtag=hashtag)
    removed_tags = existing_tags - desired_tags
    if removed_tags:
        PostHashtag.objects.filter(
            post=post, hashtag__name__in=removed_tags
        ).delete()


def refresh_post_count(user):
    from accounts.models import Profile

    Profile.objects.filter(user=user).update(
        post_count=Post.objects.filter(user=user, state=Post.State.PUBLISHED).count()
    )


def notify_mentions(sender, text, target, verb='mention'):
    """Notify the users tagged in *text*, subject to their mention setting."""
    from accounts.models import Profile
    from notifications.services import notify

    usernames = parse_mentions(text)
    if not usernames:
        return

    profiles = _mentionable_profiles(usernames)
    for profile in profiles:
        if profile.user_id == sender.id:
            continue
        if profile.who_can_mention == Profile.Audience.NOBODY:
            continue
        if profile.who_can_mention == Profile.Audience.FOLLOWING:
            from graphs.models import Follow

            if not Follow.objects.filter(
                follower=profile.user, following=sender
            ).exists():
                continue
        notify(
            recipient=profile.user,
            actor=sender,
            verb=verb,
            target=target,
            url=target_url(target),
        )


def _mentionable_profiles(usernames):
    from django.db.models import Q

    from accounts.models import Profile

    profiles_query = Q()
    for name in usernames:
        profiles_query |= Q(user__username__iexact=name)
    return Profile.objects.filter(profiles_query).select_related('user')


def target_url(target):
    from django.urls import NoReverseMatch, reverse

    if hasattr(target, 'user_id'):
        try:
            return reverse('posts:detail', args=[target.id])
        except NoReverseMatch:
            return None
    return None


@transaction.atomic
def vote_poll(post, user, option):
    """Record a vote, replacing any earlier one from the same person."""
    poll = post.poll
    if poll.is_expired:
        raise ValueError('This poll has ended.')
    if option.poll_id != poll.id:
        raise ValueError('That option does not belong to this poll.')

    previous = PollVote.objects.filter(poll=poll, user=user).select_related('option').first()
    if previous and previous.option_id == option.id:
        return option

    if previous:
        PollOption.objects.filter(pk=previous.option_id).update(
            vote_count=Greatest(F('vote_count') - 1, Value(0))
        )
        previous.option = option
        previous.save(update_fields=['option'])
    else:
        PollVote.objects.get_or_create(poll=poll, user=user, defaults={'option': option})
    PollOption.objects.filter(pk=option.pk).update(vote_count=F('vote_count') + 1)
    return option


def publish_due_posts(now=None):
    """Publish every scheduled post whose time has arrived. Called by cron."""
    now = now or timezone.now()
    published = 0
    due = (
        Post.objects.filter(state=Post.State.SCHEDULED, scheduled_at__lte=now)
        .select_related('user')
        .order_by('scheduled_at')
    )
    for post in due:
        post.state = Post.State.PUBLISHED
        post.save(update_fields=['state', 'updated_at'])
        sync_hashtags(post)
        notify_mentions(post.user, post.body, post)
        published += 1
    return published


def prune_edit_history(days=None, now=None):
    """Drop superseded revisions once they are old enough that nobody wants them."""
    from .models import EDIT_HISTORY_RETENTION_DAYS, PostEditHistory

    if days is None:
        days = EDIT_HISTORY_RETENTION_DAYS
    cutoff = (now or timezone.now()) - timezone.timedelta(days=days)
    deleted, _ = PostEditHistory.objects.filter(edited_at__lt=cutoff).delete()
    return deleted or 0
