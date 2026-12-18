"""Provider subscription plans and subscriptions."""
from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class SubscriptionPlan(TimeStampedModel):
    class BillingPeriod(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"
        YEARLY = "yearly", "Yearly"

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80, unique=True)
    description = models.TextField(blank=True)
    price = models.DecimalField("price (RWF)", max_digits=12, decimal_places=0, default=0)
    billing_period = models.CharField(max_length=20, choices=BillingPeriod.choices, default=BillingPeriod.MONTHLY)
    duration_days = models.PositiveIntegerField(default=30, help_text="Number of days the subscription stays active.")
    features = models.JSONField(default=list, blank=True, help_text="List of feature descriptions shown on the plans page.")
    max_vehicles = models.PositiveIntegerField(null=True, blank=True, help_text="Leave empty for unlimited.")
    max_trips_per_month = models.PositiveIntegerField(null=True, blank=True, help_text="Leave empty for unlimited.")
    commission_discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, help_text="Informational discount shown on the plan."
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price"]

    def __str__(self):
        return self.name

    @property
    def is_free(self) -> bool:
        return self.price <= 0

    def clean(self):
        if isinstance(self.features, str):
            raise models.ValidationError("Features must be a list of text items.")


class ProviderSubscription(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Pending payment"
        ACTIVE = "active", "Active"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="subscriptions")
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_PAYMENT, db_index=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True, db_index=True)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    payment = models.ForeignKey(
        "payments.Payment", null=True, blank=True, on_delete=models.SET_NULL, related_name="subscriptions"
    )
    auto_renew = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["provider", "status", "end_date"])]

    def __str__(self):
        return f"{self.provider.display_name} - {self.plan.name} ({self.status})"

    @property
    def is_current(self) -> bool:
        return bool(self.status == self.Status.ACTIVE and self.end_date and self.end_date >= timezone.localdate())
