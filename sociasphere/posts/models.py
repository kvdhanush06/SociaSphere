from django.conf import settings
from django.core.validators import URLValidator
from django.db import models
from django.utils import timezone

from core.upload_validation import validate_image_upload, validate_video_upload

validate_tenor_url = URLValidator(
    schemes=['https'],
    message='Only Tenor GIF links can be attached.',
)


EDIT_HISTORY_RETENTION_DAYS = 30


class Post(models.Model):
    class Visibility(models.TextChoices):
        PUBLIC = 'public', 'Public'
        FOLLOWERS = 'followers', 'Followers only'
        CLOSE_FRIENDS = 'close_friends', 'Close friends'
        PRIVATE = 'private', 'Only me'

    class State(models.TextChoices):
        PUBLISHED = 'published', 'Published'
        DRAFT = 'draft', 'Draft'
        SCHEDULED = 'scheduled', 'Scheduled'
        REMOVED = 'removed', 'Removed by moderators'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name='posts', on_delete=models.CASCADE,
    )
    body = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    visibility = models.CharField(
        max_length=20, choices=Visibility.choices, default=Visibility.PUBLIC,
    )
    state = models.CharField(
        max_length=12, choices=State.choices, default=State.PUBLISHED, db_index=True,
    )
    scheduled_at = models.DateTimeField(null=True, blank=True)
    language = models.CharField(max_length=10, blank=True, default='')
    gif_url = models.URLField(
        max_length=500, blank=True, default='', validators=[validate_tenor_url]
    )

    shared_from = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.SET_NULL, related_name='reposts',
    )
    community = models.ForeignKey(
        'communities.Community', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='posts',
    )

    likes = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name='post_likes', blank=True,
    )

    like_count = models.PositiveIntegerField(default=0)
    comment_count = models.PositiveIntegerField(default=0)
    repost_count = models.PositiveIntegerField(default=0)
    view_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['-created_at', '-id']),
            models.Index(fields=['state', '-created_at']),
            models.Index(fields=['visibility', '-created_at']),
            models.Index(fields=['community', '-created_at']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(repost_count__gte=0)
                & models.Q(like_count__gte=0)
                & models.Q(comment_count__gte=0),
                name='post_counts_not_negative',
            ),
        ]

    def __str__(self):
        return '%s: %s' % (self.user, self.body[:50])

    @property
    def is_edited(self):
        return self.edited_at is not None

    @property
    def is_draft_like(self):
        return self.state in (self.State.DRAFT, self.State.SCHEDULED)


class PostImage(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='images')
    image = models.ImageField(upload_to='post_images/', validators=[validate_image_upload])
    order = models.PositiveSmallIntegerField(default=0)
    alt_text = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        ordering = ['order']
        constraints = [
            models.UniqueConstraint(fields=['post', 'order'], name='uniq_post_image_order'),
        ]

    def delete(self, *args, **kwargs):
        image_name = self.image.name
        delete_result = super().delete(*args, **kwargs)
        if image_name:
            from core.storage import delete_file

            delete_file(image_name)
        return delete_result

class PostVideo(models.Model):
    post = models.OneToOneField(
        Post, on_delete=models.CASCADE, related_name='video', null=True, blank=True
    )
    video = models.FileField(upload_to='post_videos/', validators=[validate_video_upload])

    def delete(self, *args, **kwargs):
        video_name = self.video.name
        delete_result = super().delete(*args, **kwargs)
        if video_name:
            from core.storage import delete_file

            delete_file(video_name)
        return delete_result

    def __str__(self):
        return 'Video on post %s' % self.post_id


class Poll(models.Model):
    post = models.OneToOneField(Post, on_delete=models.CASCADE, related_name='poll')
    expires_at = models.DateTimeField(null=True, blank=True)

    @property
    def is_expired(self):
        return bool(self.expires_at and timezone.now() >= self.expires_at)

    @property
    def total_votes(self):
        return sum(option.vote_count for option in self.options.all())


class PollOption(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='options')
    text = models.CharField(max_length=100)
    vote_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return self.text


class PollVote(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='votes')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='poll_votes',
    )
    option = models.ForeignKey(PollOption, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['poll', 'user'], name='uniq_poll_vote'),
        ]


class PostEditHistory(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='edit_history')
    body = models.TextField()
    edited_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-edited_at']


class PostView(models.Model):
    """One row per viewer per post, which is what makes view counts honest.

    A cache counter cannot tell the difference between a reload and a new
    reader, so it drifts upwards every time somebody refreshes.
    """

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='views')
    viewer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name='post_views',
    )
    fingerprint = models.CharField(max_length=64)
    viewed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['post', 'fingerprint'], name='uniq_post_view'
            ),
        ]


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comments',
    )
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.CASCADE, related_name='replies',
    )
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    is_deleted = models.BooleanField(default=False)
    is_pending = models.BooleanField(default=False, db_index=True)

    like_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['post', 'created_at']),
            models.Index(fields=['author', '-created_at']),
        ]

    def __str__(self):
        return '%s on post %s: %s' % (self.author, self.post_id, self.body[:40])


class CommentLike(models.Model):
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name='likes')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comment_likes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['comment', 'user'], name='uniq_comment_like'),
        ]


class Hashtag(models.Model):
    name = models.CharField(max_length=50, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return '#%s' % self.name


class PostHashtag(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='post_hashtags')
    hashtag = models.ForeignKey(Hashtag, on_delete=models.CASCADE, related_name='post_hashtags')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['post', 'hashtag'], name='uniq_post_hashtag'),
        ]
        indexes = [models.Index(fields=['hashtag', '-created_at'])]

    def __str__(self):
        return '%s#%s' % (self.post_id, self.hashtag.name)
