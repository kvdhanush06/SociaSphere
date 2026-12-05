"""Profile auto-creation and verification helpers."""

from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid='accounts-create-profile')
def create_profile(sender, instance, created, **kwargs):
    if created:
        from accounts.models import Profile

        Profile.objects.get_or_create(user=instance)
