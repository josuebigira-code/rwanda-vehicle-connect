"""Release expired seat holds. Run from cron if Celery Beat is not running."""
from django.core.management.base import BaseCommand

from apps.shared_transport.services import release_expired_holds, send_upcoming_trip_reminders


class Command(BaseCommand):
    help = "Expire unpaid seat holds and send upcoming trip reminders."

    def add_arguments(self, parser):
        parser.add_argument("--reminders", action="store_true", help="Also send 24-hour trip reminders.")

    def handle(self, *args, **options):
        expired = release_expired_holds()
        self.stdout.write(self.style.SUCCESS(f"Expired {expired} seat hold booking(s)."))
        if options["reminders"]:
            sent = send_upcoming_trip_reminders()
            self.stdout.write(self.style.SUCCESS(f"Sent {sent} trip reminder(s)."))
