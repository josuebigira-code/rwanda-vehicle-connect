"""Run the scheduled maintenance jobs without Celery.

Used by the ``run_scheduled_tasks`` management command and by the protected
``/internal/tasks/run/`` endpoint. Hosts without a background worker can call
the endpoint from an external cron (for example a GitHub Actions schedule).
"""
import logging

logger = logging.getLogger(__name__)


def run_scheduled_tasks() -> dict:
    """Run every due maintenance job and return the counts.

    Each job runs in its own try block so one failure does not stop the others.
    Jobs are idempotent and safe to run more often than their schedule.
    """
    from apps.accounts.services import expire_api_tokens
    from apps.payments.services import refresh_pending_payments
    from apps.rentals.services import expire_unpaid_rentals
    from apps.shared_transport.services import release_expired_holds, send_upcoming_trip_reminders
    from apps.subscriptions.services import expire_due_subscriptions

    jobs = (
        ("release_expired_seat_holds", release_expired_holds),
        ("expire_unpaid_rental_bookings", expire_unpaid_rentals),
        ("refresh_pending_payments", refresh_pending_payments),
        ("send_upcoming_trip_reminders", send_upcoming_trip_reminders),
        ("expire_subscriptions", expire_due_subscriptions),
        ("expire_api_tokens", expire_api_tokens),
    )
    results = {}
    for name, job in jobs:
        try:
            results[name] = job()
        except Exception:  # pragma: no cover - defensive; keep other jobs running
            logger.exception("Scheduled job failed: %s", name)
            results[name] = "error"
    return results
