from celery import shared_task


@shared_task
def refresh_pending_payments():
    from .services import refresh_pending_payments as refresh

    return refresh()
