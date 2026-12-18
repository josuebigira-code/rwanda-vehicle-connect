from celery import shared_task


@shared_task
def expire_unpaid_rental_bookings():
    from .services import expire_unpaid_rentals

    return expire_unpaid_rentals()
