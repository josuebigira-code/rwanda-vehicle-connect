from celery import shared_task


@shared_task
def release_expired_seat_holds():
    from .services import release_expired_holds

    return release_expired_holds()


@shared_task
def send_upcoming_trip_reminders():
    from .services import send_upcoming_trip_reminders as send_reminders

    return send_reminders()
