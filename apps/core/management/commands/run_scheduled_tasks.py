"""Run all scheduled maintenance jobs once (for cron hosts without Celery)."""
from django.core.management.base import BaseCommand

from apps.core.scheduled import run_scheduled_tasks


class Command(BaseCommand):
    help = "Run seat-hold release, unpaid booking expiry, trip reminders and subscription expiry once."

    def handle(self, *args, **options):
        results = run_scheduled_tasks()
        for name, value in results.items():
            self.stdout.write(self.style.SUCCESS(f"{name}: {value}"))
