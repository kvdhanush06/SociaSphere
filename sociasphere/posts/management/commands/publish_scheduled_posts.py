"""Publish scheduled posts whose time has arrived.

Run from a scheduler (Render cron): python manage.py publish_scheduled_posts
"""

from django.core.management.base import BaseCommand

from posts.services import publish_due_posts


class Command(BaseCommand):
    help = 'Publish scheduled posts that are due.'

    def handle(self, *args, **options):
        published_count = publish_due_posts()
        self.stdout.write(
            self.style.SUCCESS(
                f'Published {published_count} scheduled post(s).'
            )
        )
