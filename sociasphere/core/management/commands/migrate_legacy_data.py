"""One-shot legacy data migration from the old dashboard app.

Copies dashboard_profile rows (avatar, bio, links) into the new accounts
Profile and converts the old self-referencing follows M2M into explicit
Follow edges. Safe to re-run; skips entirely when the legacy table is absent
(fresh installs).
"""

from django.core.management.base import BaseCommand
from django.db import connection


def legacy_table_exists():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='dashboard_profile'"
        )
        return cursor.fetchone() is not None


class Command(BaseCommand):
    help = 'Migrate legacy dashboard profile/follow data into the new schema.'

    def handle(self, *args, **options):
        if not legacy_table_exists():
            self.stdout.write('No legacy dashboard_profile table — nothing to migrate.')
            return

        from accounts.models import Profile
        from django.contrib.auth.models import User
        from graphs.models import Follow

        migrated_profiles = 0
        migrated_edges = 0

        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT user_id, profile_image, profile_bio, homepage_link, '
                'facebook_link, instagram_link, linkedin_link '
                'FROM dashboard_profile'
            )
            rows = cursor.fetchall()

        for (user_id, image, bio, homepage, facebook, instagram, linkedin) in rows:
            if not User.objects.filter(pk=user_id).exists():
                continue
            profile, created = Profile.objects.get_or_create(user_id=user_id)
            if created or not profile.profile_image:
                profile.profile_image = image or None
            profile.profile_bio = profile.profile_bio or bio or ''
            profile.homepage_link = profile.homepage_link or homepage
            profile.facebook_link = profile.facebook_link or facebook
            profile.instagram_link = profile.instagram_link or instagram
            profile.linkedin_link = profile.linkedin_link or linkedin
            profile.save()
            migrated_profiles += 1

        with connection.cursor() as cursor:
            cursor.execute(
                'SELECT from_profile_id, to_profile_id FROM dashboard_profile_follows'
            )
            edge_rows = cursor.fetchall()

        profile_user_ids = dict(
            Profile.objects.values_list('id', 'user_id')
        )
        for from_profile_id, to_profile_id in edge_rows:
            follower_id = profile_user_ids.get(from_profile_id)
            following_id = profile_user_ids.get(to_profile_id)
            if not follower_id or not following_id or follower_id == following_id:
                continue
            _, created = Follow.objects.get_or_create(
                follower_id=follower_id, following_id=following_id,
            )
            migrated_edges += 1 if created else 0

        for profile in Profile.objects.all():
            from graphs.services import _recount
            _recount(profile.user)

        self.stdout.write(self.style.SUCCESS(
            f'Migrated {migrated_profiles} profile(s), {migrated_edges} follow edge(s).'
        ))
