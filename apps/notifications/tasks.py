import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail

from .models import Notification
from .services import build_absolute_url

logger = logging.getLogger(__name__)


@shared_task
def send_notification_email(notification_id):
    """E-mail a single notification. Idempotent: skips if already sent."""
    try:
        notification = Notification.objects.select_related("user").get(pk=notification_id)
    except Notification.DoesNotExist:
        return "missing"
    if notification.email_sent:
        return "already-sent"
    user = notification.user
    if not user.is_active or not user.email:
        return "skipped"
    link = build_absolute_url(notification.url)
    body_lines = [notification.body or notification.title]
    if link:
        body_lines += ["", f"Open: {link}"]
    body_lines += ["", "— Rwanda Vehicle Connect", "You can change e-mail preferences in your account settings."]
    try:
        send_mail(
            subject=f"[Rwanda Vehicle Connect] {notification.title}",
            message="\n".join(body_lines),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:  # pragma: no cover - depends on e-mail provider
        logger.exception("Could not send notification e-mail %s", notification.pk)
        return "error"
    notification.email_sent = True
    notification.save(update_fields=["email_sent", "updated_at"])
    return "sent"
