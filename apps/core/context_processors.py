from django.conf import settings
from django.utils import timezone

from .models import PlatformSetting


def site_context(request):
    """Brand, public platform settings and unread counters for the navbar."""
    context = {
        "BRAND_NAME": "Rwanda Vehicle Connect",
        "current_year": timezone.now().year,
        "SUPPORT_EMAIL": PlatformSetting.get_value("brand.support_email", "") or "",
        "SUPPORT_PHONE": PlatformSetting.get_value("brand.support_phone", "") or "",
        "SITE_DEBUG": settings.DEBUG,
        "unread_notifications": 0,
        "unread_messages": 0,
        "user_is_provider": False,
        "user_is_admin": False,
    }
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        from apps.messaging.services import unread_message_count
        from apps.notifications.models import Notification

        context["unread_notifications"] = Notification.objects.filter(user=user, is_read=False).count()
        context["unread_messages"] = unread_message_count(user)
        context["user_is_provider"] = user.has_capability("provider")
        context["user_is_admin"] = user.is_platform_admin
    return context
