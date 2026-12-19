"""Payment records, gateway transactions, refunds, commission and settlements.

Money-relevant states are only changed by `apps.payments.services` inside
database transactions. A payment is never marked successful because of a
browser redirect.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.services import create_reference


class Payment(TimeStampedModel):
    class Method(models.TextChoices):
        MTN_MOMO = "mtn_momo", "MTN Mobile Money"
        AIRTEL_MONEY = "airtel_money", "Airtel Money"
        CARD = "card", "Card"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CASH = "cash", "Cash to provider"

    class Purpose(models.TextChoices):
        BOOKING_PAYMENT = "booking_payment", "Booking payment"
        DEPOSIT = "deposit", "Rental deposit"
        SUBSCRIPTION = "subscription", "Provider subscription"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        SUCCESSFUL = "successful", "Successful"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"
        REFUNDED = "refunded", "Refunded"
        PARTIALLY_REFUNDED = "partially_refunded", "Partially refunded"

    reference = models.CharField(max_length=24, unique=True)
    payer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="payments_made")
    provider = models.ForeignKey(
        "providers.ProviderProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="payments_received"
    )
    rental_booking = models.ForeignKey(
        "rentals.RentalBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="payments"
    )
    passenger_booking = models.ForeignKey(
        "shared_transport.PassengerBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="payments"
    )
    purpose = models.CharField(max_length=20, choices=Purpose.choices, db_index=True)
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    currency = models.CharField(max_length=3, default="RWF")
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.MTN_MOMO)
    gateway = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    gateway_reference = models.CharField(max_length=120, blank=True, db_index=True)
    checkout_url = models.CharField(max_length=500, blank=True)
    instructions = models.TextField(blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["rental_booking", "status"]),
            models.Index(fields=["passenger_booking", "status"]),
            models.Index(fields=["purpose", "status"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="payment_amount_positive"),
        ]

    def __str__(self):
        return f"{self.reference} - {self.amount} {self.currency} ({self.status})"

    def get_absolute_url(self):
        return reverse("payments:return", args=[self.reference])

    @property
    def is_successful(self) -> bool:
        return self.status in (self.Status.SUCCESSFUL, self.Status.PARTIALLY_REFUNDED)

    @property
    def refunded_total(self):
        from django.db.models import Sum

        return self.refunds.filter(status=Refund.Status.COMPLETED).aggregate(total=Sum("amount"))["total"] or 0

    @property
    def refundable_amount(self):
        from django.db.models import Sum

        if not self.is_successful:
            return 0
        reserved = self.refunds.filter(
            status__in=[Refund.Status.PENDING, Refund.Status.PROCESSING, Refund.Status.COMPLETED]
        ).aggregate(total=Sum("amount"))["total"] or 0
        return max(self.amount - reserved, 0)


class PaymentTransaction(TimeStampedModel):
    """Immutable log of every gateway interaction (for audit and idempotency)."""

    class Kind(models.TextChoices):
        INITIATION = "initiation", "Initiation"
        CALLBACK = "callback", "Gateway callback"
        VERIFICATION = "verification", "Status verification"
        REFUND = "refund", "Refund"
        NOTE = "note", "Note"

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="transactions")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    reference = models.CharField(max_length=120, blank=True)
    idempotency_key = models.CharField(max_length=200, unique=True, null=True, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    signature_valid = models.BooleanField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.kind} {self.reference} ({self.payment_id})"


class Refund(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    reason = models.CharField(max_length=255)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    gateway_reference = models.CharField(max_length=120, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds_requested"
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds_processed"
    )
    processed_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="refund_amount_positive")]

    def __str__(self):
        return f"Refund {self.amount} for {self.payment.reference} ({self.status})"


class Commission(TimeStampedModel):
    """Platform commission owed by a provider for a confirmed booking.

    ACCRUED means the commission is recorded as owed. It is NOT collected
    until a settlement is marked as paid by an administrator.
    """

    class Status(models.TextChoices):
        ACCRUED = "accrued", "Accrued (owed)"
        SETTLED = "settled", "Settled"
        WAIVED = "waived", "Waived"
        REVERSED = "reversed", "Reversed"

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.PROTECT, related_name="commissions")
    rental_booking = models.ForeignKey(
        "rentals.RentalBooking", null=True, blank=True, on_delete=models.PROTECT, related_name="commissions"
    )
    passenger_booking = models.ForeignKey(
        "shared_transport.PassengerBooking", null=True, blank=True, on_delete=models.PROTECT, related_name="commissions"
    )
    booking_reference = models.CharField(max_length=24, db_index=True)
    booking_amount = models.DecimalField(max_digits=12, decimal_places=0)
    rate_percent = models.DecimalField(max_digits=5, decimal_places=2)
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    currency = models.CharField(max_length=3, default="RWF")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACCRUED, db_index=True)
    settlement = models.ForeignKey(
        "payments.ProviderSettlement", null=True, blank=True, on_delete=models.SET_NULL, related_name="commissions"
    )
    accrued_at = models.DateTimeField(default=timezone.now)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["provider", "status"])]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gte=0), name="commission_amount_non_negative"),
            models.CheckConstraint(
                condition=(
                    (Q(rental_booking__isnull=False, passenger_booking__isnull=True))
                    | (Q(rental_booking__isnull=True, passenger_booking__isnull=False))
                ),
                name="commission_for_exactly_one_booking",
            ),
            models.UniqueConstraint(
                fields=["rental_booking"], condition=Q(rental_booking__isnull=False), name="uniq_commission_per_rental"
            ),
            models.UniqueConstraint(
                fields=["passenger_booking"],
                condition=Q(passenger_booking__isnull=False),
                name="uniq_commission_per_passenger_booking",
            ),
        ]

    def __str__(self):
        return f"Commission {self.amount} {self.currency} on {self.booking_reference} ({self.status})"


class ProviderSettlement(TimeStampedModel):
    """Record of commission owed by a provider being settled with the platform."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending payment"
        PAID = "paid", "Paid"
        VOID = "void", "Void"

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.PROTECT, related_name="settlements")
    reference = models.CharField(max_length=24, unique=True)
    period_start = models.DateField()
    period_end = models.DateField()
    total_commission = models.DecimalField(max_digits=12, decimal_places=0)
    amount_received = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    method = models.CharField(max_length=60, blank=True)
    notes = models.TextField(blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="settlements_recorded"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Settlement {self.reference} - {self.provider.display_name} ({self.status})"


class Dispute(TimeStampedModel):
    """A customer or provider dispute about a booking or payment."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        UNDER_REVIEW = "under_review", "Under review"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    reference = models.CharField(max_length=24, unique=True)
    payment = models.ForeignKey(Payment, null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes")
    rental_booking = models.ForeignKey("rentals.RentalBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes")
    passenger_booking = models.ForeignKey("shared_transport.PassengerBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes")
    raised_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="disputes_raised")
    against_provider = models.ForeignKey("providers.ProviderProfile", null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes_against")
    reason = models.CharField(max_length=255)
    details = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN, db_index=True)
    resolution = models.TextField(blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="disputes_resolved")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = create_reference("DSP")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Dispute {self.reference} ({self.status})"
