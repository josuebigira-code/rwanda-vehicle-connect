"""Seed platform settings, vehicle categories and subscription plans.

Safe to run repeatedly (idempotent). Edit values later from the admin dashboard.
Usage: python manage.py seed_platform
"""
from django.core.management.base import BaseCommand

from apps.core.models import DEFAULT_PLATFORM_SETTINGS, PlatformSetting
from apps.subscriptions.models import SubscriptionPlan
from apps.vehicles.models import VehicleCategory

CATEGORIES = [
    ("Cars", "cars", "bi-car-front", "Sedans and hatchbacks for city and country travel.", 1),
    ("SUVs", "suvs", "bi-compass", "4x4 and crossover vehicles for any road.", 2),
    ("Minivans", "minivans", "bi-people", "Comfortable people carriers for families and groups.", 3),
    ("Vans", "vans", "bi-box-seam", "Passenger and cargo vans for groups and luggage.", 4),
    ("Buses", "buses", "bi-bus-front", "Coaches and minibuses for large groups and tours.", 5),
]

PLANS = [
    {
        "name": "Free",
        "slug": "free",
        "description": "Start listing your vehicles and publishing trips at no cost.",
        "price": 0,
        "billing_period": "monthly",
        "duration_days": 30,
        "features": [
            "Up to 2 vehicle listings",
            "Up to 10 scheduled trips per month",
            "Standard commission rate",
            "Booking and reservation management",
        ],
        "max_vehicles": 2,
        "max_trips_per_month": 10,
        "commission_discount_percent": 0,
        "sort_order": 1,
    },
    {
        "name": "Basic",
        "slug": "basic",
        "description": "For growing rental businesses and transport operators.",
        "price": 15000,
        "billing_period": "monthly",
        "duration_days": 30,
        "features": [
            "Up to 10 vehicle listings",
            "Up to 60 scheduled trips per month",
            "Recurring trip schedules",
            "Standard commission rate",
        ],
        "max_vehicles": 10,
        "max_trips_per_month": 60,
        "commission_discount_percent": 0,
        "sort_order": 2,
    },
    {
        "name": "Premium",
        "slug": "premium",
        "description": "For established fleets that need more capacity.",
        "price": 35000,
        "billing_period": "monthly",
        "duration_days": 30,
        "features": [
            "Up to 40 vehicle listings",
            "Up to 300 scheduled trips per month",
            "Recurring trip schedules",
            "Priority e-mail support",
        ],
        "max_vehicles": 40,
        "max_trips_per_month": 300,
        "commission_discount_percent": 0,
        "sort_order": 3,
    },
    {
        "name": "Business",
        "slug": "business",
        "description": "Unlimited listings and trips for companies and large fleets.",
        "price": 75000,
        "billing_period": "monthly",
        "duration_days": 30,
        "features": [
            "Unlimited vehicle listings",
            "Unlimited scheduled trips",
            "Recurring trip schedules",
            "Priority support and onboarding help",
        ],
        "max_vehicles": None,
        "max_trips_per_month": None,
        "commission_discount_percent": 0,
        "sort_order": 4,
    },
]


class Command(BaseCommand):
    help = "Seed default platform settings, vehicle categories and subscription plans."

    def handle(self, *args, **options):
        settings_created = 0
        for key, value, value_type, label, description, is_public in DEFAULT_PLATFORM_SETTINGS:
            _, created = PlatformSetting.objects.get_or_create(
                key=key,
                defaults={
                    "value": value,
                    "value_type": value_type,
                    "label": label,
                    "description": description,
                    "is_public": is_public,
                },
            )
            settings_created += int(created)

        categories_created = 0
        for name, slug, icon, description, order in CATEGORIES:
            _, created = VehicleCategory.objects.update_or_create(
                slug=slug,
                defaults={"name": name, "icon": icon, "description": description, "sort_order": order, "is_active": True},
            )
            categories_created += int(created)

        plans_created = 0
        for plan in PLANS:
            _, created = SubscriptionPlan.objects.update_or_create(slug=plan["slug"], defaults=plan)
            plans_created += int(created)

        self.stdout.write(
            self.style.SUCCESS(
                f"Platform ready: {settings_created} new setting(s), {categories_created} new category(ies), {plans_created} new plan(s)."
            )
        )
