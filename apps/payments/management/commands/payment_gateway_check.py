"""Check the payment gateway configuration without moving money."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.payments.gateways import GatewayNotConfigured, get_gateway


class Command(BaseCommand):
    help = "Show the selected payment gateway, check credentials, and optionally test login."

    def add_arguments(self, parser):
        parser.add_argument(
            "--test-auth",
            action="store_true",
            help="Ask the gateway for an access token (no payment is created).",
        )

    def handle(self, *args, **options):
        name = settings.PAYMENTS.get("GATEWAY", "sandbox")
        callback = settings.PAYMENTS.get("CALLBACK_BASE_URL", "")
        self.stdout.write(f"Gateway: {name}")
        self.stdout.write(f"Callback base URL: {callback}")
        if not settings.DEBUG and not callback.startswith("https://"):
            self.stdout.write(self.style.WARNING("Callback base URL should use HTTPS in production."))

        try:
            gateway = get_gateway(name)
        except GatewayNotConfigured as exc:
            raise CommandError(str(exc)) from exc

        if name == "sandbox":
            self.stdout.write(
                self.style.WARNING(
                    "Sandbox moves no real money. Set PAYMENT_GATEWAY=mtn_momo or airtel_money for real payments."
                )
            )
            return

        if not gateway.is_configured():
            raise CommandError(f"{gateway.display_name} is missing credentials. Check the environment variables.")

        self.stdout.write(self.style.SUCCESS(f"{gateway.display_name} credentials are present."))
        if options["test_auth"]:
            try:
                token = gateway._get_token()
            except Exception as exc:
                raise CommandError(f"Authentication failed: {exc}") from exc
            self.stdout.write(self.style.SUCCESS(f"Authentication works (token length {len(token)})."))
