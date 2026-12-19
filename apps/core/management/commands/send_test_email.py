"""Send a test e-mail to confirm the SMTP settings work."""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test e-mail using the current e-mail settings."

    def add_arguments(self, parser):
        parser.add_argument("--to", required=True, help="Recipient e-mail address.")

    def handle(self, *args, **options):
        recipient = options["to"]
        backend = settings.EMAIL_BACKEND.rsplit(".", 1)[-1]
        self.stdout.write(f"Backend: {backend} | Host: {settings.EMAIL_HOST}:{settings.EMAIL_PORT}")
        try:
            sent = send_mail(
                subject="[Rwanda Vehicle Connect] Test e-mail",
                message="This is a test message from Rwanda Vehicle Connect. E-mail delivery works.",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[recipient],
                fail_silently=False,
            )
        except Exception as exc:
            raise CommandError(f"Could not send test e-mail: {exc}") from exc
        if not sent:
            raise CommandError("The e-mail backend reported that no message was sent.")
        self.stdout.write(self.style.SUCCESS(f"Test e-mail sent to {recipient}."))
