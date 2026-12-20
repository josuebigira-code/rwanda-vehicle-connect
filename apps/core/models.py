"""Shared models: timestamps, audit log and configurable platform settings."""
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    """Immutable trail of security- and money-relevant actions."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=100, db_index=True)
    target_type = models.CharField(max_length=80, blank=True)
    target_id = models.CharField(max_length=64, blank=True)
    description = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} ({self.target_type}:{self.target_id})"


class PlatformSetting(models.Model):
    """Key/value platform configuration editable from the admin dashboard.

    Commission rates, payment policies and cancellation rules live here so
    they are never hard-coded.
    """

    class ValueType(models.TextChoices):
        STRING = "str", "Text"
        INTEGER = "int", "Whole number"
        DECIMAL = "decimal", "Decimal"
        BOOLEAN = "bool", "Yes / No"
        JSON = "json", "JSON"

    key = models.CharField(max_length=100, unique=True)
    value = models.TextField(blank=True)
    value_type = models.CharField(max_length=10, choices=ValueType.choices, default=ValueType.STRING)
    label = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    is_public = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return self.key

    def clean(self):
        # Validate the value against its declared type before saving.
        try:
            self.typed_value
        except (ValueError, InvalidOperation, ValidationError) as exc:
            raise ValidationError({"value": str(exc)})

    @property
    def typed_value(self):
        raw = self.value
        if self.value_type == self.ValueType.INTEGER:
            return int(raw)
        if self.value_type == self.ValueType.DECIMAL:
            return Decimal(raw)
        if self.value_type == self.ValueType.BOOLEAN:
            return raw.strip().lower() in ("1", "true", "yes", "on")
        if self.value_type == self.ValueType.JSON:
            import json

            return json.loads(raw or "null")
        return raw

    @classmethod
    def get_value(cls, key, default=None):
        try:
            return cls.objects.get(key=key).typed_value
        except cls.DoesNotExist:
            return default

    @classmethod
    def set_value(cls, key, value, *, label=None, value_type=None, description="", is_public=False):
        setting, created = cls.objects.get_or_create(
            key=key,
            defaults={
                "label": label or key,
                "value_type": value_type or cls.ValueType.STRING,
                "description": description,
                "is_public": is_public,
            },
        )
        if isinstance(value, bool):
            raw = "true" if value else "false"
        elif isinstance(value, (dict, list)):
            import json

            raw = json.dumps(value)
        else:
            raw = str(value)
        setting.value = raw
        setting.save()
        return setting


DEFAULT_PLATFORM_SETTINGS = [
    # key, value, type, label, description, is_public
    ("commission.rate_percent", "5.00", "decimal", "Commission rate (%)",
     "Percentage the platform earns on every successful booking, owed by the provider.", True),
    ("rental.payment_policy", "record_only", "str", "Rental payment policy",
     "record_only: customer pays provider directly, booking confirms instantly. "
     "deposit: customer pays a deposit online before confirmation. "
     "full_online: customer pays the full rental online before confirmation.", True),
    ("rental.deposit_percent", "30", "decimal", "Rental deposit (%)",
     "Share of the rental total charged online when the policy is 'deposit'.", True),
    ("rental.cancellation.full_refund_days", "3", "int", "Rental free-cancellation window (days)",
     "Days before pickup within which a prepaid rental is refunded in full.", True),
    ("rental.cancellation.partial_refund_percent", "50", "decimal", "Rental late-cancellation refund (%)",
     "Share of the prepaid amount refunded for cancellations inside the free window.", True),
    ("passenger.booking_deadline_minutes", "120", "int", "Seat booking deadline (minutes before departure)",
     "Default deadline used when a provider does not set one for a trip.", True),
    ("passenger.seat_hold_minutes", "15", "int", "Seat hold expiry (minutes)",
     "Minutes a selected seat stays reserved while the passenger completes payment.", True),
    ("passenger.cancellation.full_refund_hours", "24", "int", "Seat free-cancellation window (hours)",
     "Hours before departure within which a passenger booking is refunded in full.", True),
    ("passenger.cancellation.partial_refund_percent", "50", "decimal", "Seat late-cancellation refund (%)",
     "Share of the fare refunded for cancellations inside the free window.", True),
    ("subscription.free_max_vehicles", "2", "int", "Free plan vehicle limit",
     "Maximum active vehicle listings for providers without a paid subscription.", False),
    ("brand.support_email", "support@rwandavehicleconnect.rw", "str", "Support e-mail",
     "Address shown on the contact and help pages.", True),
    ("brand.support_phone", "", "str", "Support phone",
     "Phone number shown on the contact page. Leave empty to hide.", True),
]


class CarbonOffset(models.Model):
    """A recorded carbon offset for a trip or rental booking."""

    class TargetType(models.TextChoices):
        TRIP = "trip", "Trip"
        RENTAL = "rental", "Rental"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="carbon_offsets")
    target_type = models.CharField(max_length=10, choices=TargetType.choices)
    target_id = models.CharField(max_length=64)
    estimated_kg = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    offset_amount_rwf = models.DecimalField(max_digits=10, decimal_places=0, default=0)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user.email}: {self.estimated_kg} kg ({self.target_type}:{self.target_id})"
