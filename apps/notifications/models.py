"""In-app notifications and per-user notification preferences."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Notification(TimeStampedModel):
    class Kind(models.TextChoices):
        ACCOUNT = "account", "Account"
        PROVIDER_VERIFICATION = "provider_verification", "Provider verification"
        BOOKING = "booking", "Booking"
        BOOKING_CONFIRMED = "booking_confirmed", "Booking confirmation"
        BOOKING_CANCELLED = "booking_cancelled", "Booking cancellation"
        PAYMENT = "payment", "Payment"
        REFUND = "refund", "Refund"
        TRIP_REMINDER = "trip_reminder", "Trip reminder"
        TRIP_CHANGE = "trip_change", "Trip change"
        MESSAGE = "message", "New message"
        SUBSCRIPTION = "subscription", "Subscription"
        SYSTEM = "system", "System"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=30, choices=Kind.choices, default=Kind.SYSTEM, db_index=True)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    url = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    email_sent = models.BooleanField(default=False)
    sms_sent = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read", "-created_at"])]

    def __str__(self):
        return f"{self.kind}: {self.title} -> {self.user.email}"


class NotificationPreference(TimeStampedModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preference")
    in_app = models.BooleanField(default=True)
    email = models.BooleanField(default=True, help_text="Send notification e-mails.")
    sms = models.BooleanField(default=False, help_text="Send notification SMS messages.")
    booking_updates = models.BooleanField(default=True)
    trip_updates = models.BooleanField(default=True)
    messages = models.BooleanField(default=True)
    payments = models.BooleanField(default=True)
    marketing = models.BooleanField(default=False)

    def __str__(self):
        return f"Preferences of {self.user.email}"
