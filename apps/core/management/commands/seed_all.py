"""One-command initial data setup: platform settings + verified locations.

Usage: python manage.py seed_all
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Seed platform settings, categories, plans and all Rwanda locations."

    def handle(self, *args, **options):
        call_command("seed_platform")
        call_command("seed_locations")
        self.stdout.write(self.style.SUCCESS("Initial data is ready."))
