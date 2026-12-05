"""Execute account deletions whose grace period has elapsed (cron job)."""

from django.core.management.base import BaseCommand

from privacy.services import process_due_deletions


class Command(BaseCommand):
    help = 'Delete accounts whose 14-day grace period has elapsed.'

    def handle(self, *args, **options):
        count = process_due_deletions()
        self.stdout.write(self.style.SUCCESS(f'Deleted {count} account(s).'))
