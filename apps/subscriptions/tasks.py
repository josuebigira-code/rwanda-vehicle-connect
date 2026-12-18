from celery import shared_task


@shared_task
def expire_subscriptions():
    from .services import expire_due_subscriptions

    return expire_due_subscriptions()
