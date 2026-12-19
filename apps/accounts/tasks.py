from celery import shared_task


@shared_task
def expire_api_tokens(days=None, hours=None):
    from .services import expire_api_tokens as expire

    return expire(days=days, hours=hours)