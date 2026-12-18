"""Create a platform administrator account from the command line.

Usage:
    python manage.py create_admin --email admin@example.com --password "StrongPass!23" --name "Platform Admin"

When --email or --password are omitted, the command reads ADMIN_EMAIL and
ADMIN_PASSWORD from the environment. This lets the build step create the
first administrator on hosted platforms that have no shell access.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create or repair a platform administrator (role=admin, staff, superuser)."

    def add_arguments(self, parser):
        parser.add_argument("--email", default=None)
        parser.add_argument("--password", default=None)
        parser.add_argument("--name", default=None)

    def handle(self, *args, **options):
        User = get_user_model()
        email = (options["email"] or os.environ.get("ADMIN_EMAIL") or "").strip().lower()
        password = options["password"] or os.environ.get("ADMIN_PASSWORD")
        name = options["name"] or os.environ.get("ADMIN_NAME") or "Platform Administrator"

        if not email or not password:
            self.stdout.write("Admin credentials not provided; skipping.")
            return

        existing = User.objects.filter(email=email).first()
        if existing is not None:
            existing.role = "admin"
            existing.is_staff = True
            existing.is_superuser = True
            existing.is_active = True
            existing.save(update_fields=["role", "is_staff", "is_superuser", "is_active"])
            self.stdout.write(self.style.WARNING(f"Administrator {email} already exists; ensured admin access."))
            return

        admin = User.objects.create_superuser(email=email, password=password, full_name=name)
        self.stdout.write(self.style.SUCCESS(f"Administrator {admin.email} created."))
