"""Create a platform administrator account from the command line.

Usage:
    python manage.py create_admin --email admin@example.com --password "StrongPass!23" --name "Platform Admin"
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create a platform administrator (role=admin, staff, superuser)."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--password", required=True)
        parser.add_argument("--name", default="Platform Administrator")

    def handle(self, *args, **options):
        User = get_user_model()
        email = options["email"].strip().lower()
        if User.objects.filter(email=email).exists():
            raise CommandError(f"An account with e-mail {email} already exists.")
        admin = User.objects.create_superuser(email=email, password=options["password"], full_name=options["name"])
        self.stdout.write(self.style.SUCCESS(f"Administrator {admin.email} created."))
