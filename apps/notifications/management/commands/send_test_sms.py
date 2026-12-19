"""Send a test SMS to confirm the SMS provider settings work."""
from django.core.management.base import BaseCommand, CommandError

from apps.notifications.sms import SmsError, send_sms, sms_is_configured, sms_provider


class Command(BaseCommand):
    help = "Send a test SMS using the current SMS settings."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="Phone number, for example 0788123456.")

    def handle(self, *args, **options):
        self.stdout.write(f"Provider: {sms_provider()}")
        if not sms_is_configured():
            raise CommandError("The SMS provider is not configured. Set SMS_PROVIDER and the provider keys.")
        try:
            result = send_sms(options["to"], "This is a test message from Rwanda Vehicle Connect. SMS delivery works.")
        except SmsError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(f"Test SMS accepted by {result['provider']} for {result['to']}."))
