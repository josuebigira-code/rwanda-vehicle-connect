"""Celery application for Rwanda Vehicle Connect.

Background jobs (seat-hold cleanup, unpaid rental expiry, subscription expiry
checks, trip reminders) are scheduled with Celery Beat. When no broker is
configured, tasks run eagerly in development so behaviour stays correct
without Redis.

Run a worker and the scheduler in production:
    celery -A config worker --loglevel=info
    celery -A config beat --loglevel=info
If Celery cannot run on your host, schedule the same task functions with
cron, or use the equivalent management commands (see README).
"""
import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("rwanda_vehicle_connect")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    "release-expired-seat-holds": {
        "task": "apps.shared_transport.tasks.release_expired_seat_holds",
        "schedule": 60.0,
    },
    "expire-unpaid-rental-bookings": {
        "task": "apps.rentals.tasks.expire_unpaid_rental_bookings",
        "schedule": 300.0,
    },
    "expire-subscriptions": {
        "task": "apps.subscriptions.tasks.expire_subscriptions",
        "schedule": 3600.0,
    },
    "send-trip-reminders": {
        "task": "apps.shared_transport.tasks.send_upcoming_trip_reminders",
        "schedule": 300.0,
    },
    "refresh-pending-payments": {
        "task": "apps.payments.tasks.refresh_pending_payments",
        "schedule": 120.0,
    },
    "expire-api-tokens": {
        "task": "apps.accounts.tasks.expire_api_tokens",
        "schedule": 86400.0,
    },
}
