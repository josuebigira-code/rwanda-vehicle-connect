"""Celery application for Rwanda Vehicle Connect.

Background jobs (seat-hold cleanup, subscription expiry checks, trip reminders)
are scheduled with Celery Beat. When no broker is configured, tasks run eagerly
in development so behaviour stays correct without Redis.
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
    "expire-subscriptions": {
        "task": "apps.subscriptions.tasks.expire_subscriptions",
        "schedule": 3600.0,
    },
    "send-trip-reminders": {
        "task": "apps.shared_transport.tasks.send_upcoming_trip_reminders",
        "schedule": 300.0,
    },
}
