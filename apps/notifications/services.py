"""Notification service: in-app records plus e-mail and SMS delivery."""
import logging

from django.conf import settings
from django.db import transaction
from django.db.models import Q

from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)

# Which preference flag must be enabled for a given notification kind.
KIND_PREFERENCE = {
    Notification.Kind.BOOKING: "booking_updates",
    Notification.Kind.BOOKING_CONFIRMED: "booking_updates",
    Notification.Kind.BOOKING_CANCELLED: "booking_updates",
    Notification.Kind.TRIP_REMINDER: "trip_updates",
    Notification.Kind.TRIP_CHANGE: "trip_updates",
    Notification.Kind.MESSAGE: "messages",
    Notification.Kind.PAYMENT: "payments",
    Notification.Kind.REFUND: "payments",
    Notification.Kind.SUBSCRIPTION: "payments",
}


def get_preferences(user) -> NotificationPreference:
    prefs, _ = NotificationPreference.objects.get_or_create(user=user)
    return prefs


def _allowed(prefs: NotificationPreference, kind: str) -> bool:
    flag = KIND_PREFERENCE.get(kind)
    if flag is None:
        return True  # account, verification and system notices are always delivered
    return bool(getattr(prefs, flag, True))


def notify(user, *, kind, title, body="", url="", email=True):
    """Create an in-app notification and queue an e-mail copy."""
    if user is None or not getattr(user, "is_active", False):
        return None
    if kind not in Notification.Kind.values:
        kind = Notification.Kind.SYSTEM
    prefs = get_preferences(user)
    if not _allowed(prefs, kind):
        return None
    from django.utils import timezone

    notification = Notification.objects.create(
        user=user,
        kind=kind,
        title=title[:200],
        body=body,
        url=url[:300],
        read_at=None,
    )
    if email and prefs.email:
        from .tasks import send_notification_email

        transaction.on_commit(lambda: send_notification_email.delay(notification.pk))
    if prefs.sms and getattr(user, "phone", ""):
        from .tasks import send_notification_sms

        transaction.on_commit(lambda: send_notification_sms.delay(notification.pk))
    return notification


def notify_admins(*, kind, title, body="", url="", email=True):
    """Notify active staff users."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    recipients = User.objects.filter(Q(is_staff=True) | Q(role="admin"), is_active=True).distinct()
    created = []
    for user in recipients:
        n = notify(user, kind=kind, title=title, body=body, url=url, email=email)
        if n:
            created.append(n)
    return created


def unread_count(user) -> int:
    if not user.is_authenticated:
        return 0
    return Notification.objects.filter(user=user, is_read=False).count()


def mark_read(notification: Notification):
    from django.utils import timezone

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at", "updated_at"])


def mark_all_read(user) -> int:
    from django.utils import timezone

    return Notification.objects.filter(user=user, is_read=False).update(is_read=True, read_at=timezone.now())


def build_absolute_url(path: str) -> str:
    if not path:
        return ""
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return f"{settings.SITE_BASE_URL}{path}"
