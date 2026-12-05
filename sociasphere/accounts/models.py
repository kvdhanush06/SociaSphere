from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import models
from django.utils import timezone

from core.upload_validation import validate_image_upload

validate_link = URLValidator(
    schemes=['http', 'https'],
    message='Enter a full link starting with https://',
)


class Profile(models.Model):
    class Theme(models.TextChoices):
        LIGHT = 'light', 'Light'
        DARK = 'dark', 'Dark'

    class FollowPolicy(models.TextChoices):
        EVERYONE = 'everyone', 'Everyone'
        REQUEST = 'request', 'Requires approval'
        NOBODY = 'nobody', 'Nobody'

    class Audience(models.TextChoices):
        EVERYONE = 'everyone', 'Everyone'
        FOLLOWING = 'following', 'People I follow'
        NOBODY = 'nobody', 'Nobody'

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    profile_image = models.ImageField(
        null=True, blank=True, upload_to='images/',
        validators=[validate_image_upload],
    )
    cover_image = models.ImageField(
        null=True, blank=True, upload_to='covers/',
        validators=[validate_image_upload],
    )
    profile_bio = models.CharField(null=True, blank=True, max_length=500)
    location = models.CharField(max_length=100, blank=True, default='')
    skills = models.CharField(
        max_length=500, blank=True, default='',
        help_text='Comma-separated skills or interests.',
    )
    homepage_link = models.CharField(
        null=True, blank=True, max_length=200, validators=[validate_link]
    )
    facebook_link = models.CharField(
        null=True, blank=True, max_length=200, validators=[validate_link]
    )
    instagram_link = models.CharField(
        null=True, blank=True, max_length=200, validators=[validate_link]
    )
    linkedin_link = models.CharField(
        null=True, blank=True, max_length=200, validators=[validate_link]
    )

    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    pinned_post = models.ForeignKey(
        'posts.Post', null=True, blank=True, on_delete=models.SET_NULL,
        related_name='pinned_on_profiles',
    )

    theme = models.CharField(
        max_length=10, choices=Theme.choices, default=Theme.LIGHT,
    )
    is_private = models.BooleanField(default=False)

    who_can_follow = models.CharField(
        max_length=10, choices=FollowPolicy.choices,
        default=FollowPolicy.EVERYONE,
    )
    who_can_message = models.CharField(
        max_length=10, choices=Audience.choices, default=Audience.EVERYONE,
    )
    who_can_mention = models.CharField(
        max_length=10, choices=Audience.choices, default=Audience.EVERYONE,
    )
    who_can_comment = models.CharField(
        max_length=10, choices=Audience.choices, default=Audience.EVERYONE,
    )
    show_activity = models.BooleanField(default=True)

    notify_comments = models.BooleanField(default=True)
    notify_likes = models.BooleanField(default=True)
    notify_mentions = models.BooleanField(default=True)
    notify_messages = models.BooleanField(default=True)

    featured_posts = models.ManyToManyField(
        'posts.Post', blank=True, related_name='featured_on_profiles',
    )

    # Written by graphs.services and posts.services, never by hand.
    follower_count = models.PositiveIntegerField(default=0)
    following_count = models.PositiveIntegerField(default=0)
    post_count = models.PositiveIntegerField(default=0)

    # Staff flag for the moderation panel. Kept separate from is_staff so
    # someone with admin-site access cannot suspend users by default.
    is_moderator = models.BooleanField(default=False)

    suspended_until = models.DateTimeField(null=True, blank=True)
    date_modified = models.DateTimeField(auto_now=True)

    # Cloud sync state for skills. When SKILLS_CLOUD_BACKEND is configured,
    # skills can be pushed to and pulled from a remote store.
    skills_synced_at = models.DateTimeField(null=True, blank=True)
    skills_sync_status = models.CharField(
        max_length=20,
        choices=[('local', 'Local only'), ('synced', 'Synced'), ('error', 'Sync error')],
        default='local',
        blank=True,
    )

    class Meta:
        indexes = [
            models.Index(fields=['is_verified']),
            models.Index(fields=['is_private']),
            models.Index(fields=['-follower_count']),
        ]

    def __str__(self):
        return self.user.username

    def clean(self):
        super().clean()
        for field in ('homepage_link', 'facebook_link', 'instagram_link', 'linkedin_link'):
            value = getattr(self, field)
            if not value:
                continue
            try:
                validate_link(value.strip())
            except ValidationError as exc:
                raise ValidationError({field: exc.messages})

    @property
    def is_suspended(self):
        if not self.suspended_until:
            return False
        return timezone.now() < self.suspended_until

    @property
    def can_moderate(self):
        # is_superuser is not enough on its own: the flag below is what the
        # moderation panel checks, and it has to be set deliberately.
        return self.is_moderator

    @property
    def skill_list(self):
        return [item.strip() for item in (self.skills or '').split(',') if item.strip()]

    def sync_skills_to_cloud(self):
        """Push local skills to cloud storage. Returns True on success."""
        from .services import sync_skills_to_cloud_service
        return sync_skills_to_cloud_service(self)

    def pull_skills_from_cloud(self):
        """Pull skills from cloud storage, overwriting local values."""
        from .services import pull_skills_from_cloud_service
        return pull_skills_from_cloud_service(self)

    @property
    def homepage_links(self):
        """Profile links that are safe to put in an href, in display order."""
        from urllib.parse import urlparse

        links = []
        for field in ('homepage_link', 'facebook_link', 'instagram_link', 'linkedin_link'):
            value = (getattr(self, field) or '').strip()
            if not value:
                continue
            try:
                parsed = urlparse(value)
            except ValueError:
                continue
            if parsed.scheme in ('http', 'https') and parsed.netloc and not parsed.username:
                links.append(value)
        return links

    def can_follow(self, viewer_profile):
        """True when a follow edge or a request is allowed."""
        if viewer_profile is None or self.user_id == viewer_profile.user_id:
            return False
        if self.who_can_follow == self.FollowPolicy.NOBODY:
            return False
        from graphs.models import Block
        if Block.blocks(self.user_id, viewer_profile.user_id):
            return False
        return True

    def can_message(self, viewer_profile):
        if viewer_profile is None or self.user_id == viewer_profile.user_id:
            return False
        from graphs.models import Block, Follow
        if Block.blocks(self.user_id, viewer_profile.user_id):
            return False
        if self.who_can_message == self.Audience.NOBODY:
            return False
        if self.who_can_message == self.Audience.FOLLOWING:
            return Follow.objects.filter(
                follower=self.user, following=viewer_profile.user
            ).exists() or Follow.objects.filter(
                follower=viewer_profile.user, following=self.user
            ).exists()
        return True

    def can_comment(self, viewer_profile):
        if viewer_profile is None:
            return False
        if self.user_id == viewer_profile.user_id:
            return True
        from graphs.models import Block, Follow
        if Block.blocks(self.user_id, viewer_profile.user_id):
            return False
        if self.who_can_comment == self.Audience.NOBODY:
            return False
        if self.who_can_comment == self.Audience.FOLLOWING:
            return Follow.objects.filter(
                follower=viewer_profile.user, following=self.user
            ).exists()
        return True