"""Whole-vehicle rental bookings, pricing snapshots, history and cancellations."""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


class RentalBooking(models.Model):
    class Status(models.TextChoices):
        PENDING_APPROVAL = "pending_approval", "Pending provider approval"
        AWAITING_PAYMENT = "awaiting_payment", "Awaiting payment"
        CONFIRMED = "confirmed", "Confirmed"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    # Bookings in these statuses reserve the vehicle for the chosen dates.
    BLOCKING_STATUSES = (Status.PENDING_APPROVAL, Status.AWAITING_PAYMENT, Status.CONFIRMED, Status.IN_PROGRESS)
    CANCELLABLE_STATUSES = (Status.PENDING_APPROVAL, Status.AWAITING_PAYMENT, Status.CONFIRMED)

    class Arrangement(models.TextChoices):
        SELF_DRIVE = "self_drive", "Self-drive"
        CHAUFFEUR = "chauffeur", "Chauffeur-driven"

    reference = models.CharField(max_length=24, unique=True)
    vehicle = models.ForeignKey("vehicles.Vehicle", on_delete=models.PROTECT, related_name="rental_bookings")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="rental_bookings")
    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.PROTECT, related_name="rental_bookings")
    start_date = models.DateField()
    end_date = models.DateField()
    arrangement = models.CharField(max_length=12, choices=Arrangement.choices, default=Arrangement.SELF_DRIVE)
    pickup_place = models.ForeignKey(
        "locations.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="rental_pickups"
    )
    pickup_address = models.CharField(max_length=255, blank=True)
    driver = models.ForeignKey("providers.Driver", null=True, blank=True, on_delete=models.SET_NULL, related_name="rental_bookings")
    customer_notes = models.TextField(blank=True)
    provider_response = models.CharField(max_length=255, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONFIRMED, db_index=True)
    instant_booking = models.BooleanField(default=True)
    payment_policy = models.CharField(max_length=20, default="record_only")

    total_amount = models.DecimalField(max_digits=12, decimal_places=0)
    deposit_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    currency = models.CharField(max_length=3, default="RWF")

    confirmed_at = models.DateTimeField(null=True, blank=True)
    payment_due_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["vehicle", "status", "start_date", "end_date"]),
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["provider", "status"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gt=models.F("start_date")), name="rental_end_after_start"),
            models.CheckConstraint(condition=Q(total_amount__gte=0), name="rental_total_non_negative"),
        ]

    def __str__(self):
        return f"{self.reference} - {self.vehicle} ({self.status})"

    def get_absolute_url(self):
        return reverse("rentals:detail", args=[self.reference])

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def is_active(self) -> bool:
        return self.status in self.BLOCKING_STATUSES

    @property
    def can_cancel(self) -> bool:
        return self.status in self.CANCELLABLE_STATUSES

    @property
    def can_review(self) -> bool:
        return self.status == self.Status.COMPLETED and not hasattr(self, "review")

    @property
    def daily_rate(self):
        snapshot = getattr(self, "pricing_snapshot", None)
        if snapshot and snapshot.daily_rate:
            return snapshot.daily_rate
        return int(self.total_amount // self.days) if self.days else 0

    @property
    def late_days(self) -> int:
        if self.status not in (self.Status.IN_PROGRESS, self.Status.CONFIRMED):
            return 0
        return max((timezone.localdate() - self.end_date).days, 0)

    @property
    def is_late_return(self) -> bool:
        return self.late_days > 0

    @property
    def late_fee(self):
        return self.late_days * self.daily_rate

    @property
    def pending_extension(self):
        return self.extensions.filter(status=RentalExtension.Status.REQUESTED).first()

    @property
    def paid_total(self):
        from apps.payments.models import Payment

        return sum(
            (p.amount for p in self.payments.filter(status__in=[Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED])),
            0,
        )


class RentalPricingSnapshot(models.Model):
    """Immutable copy of the price calculation and commission rate at booking time."""

    booking = models.OneToOneField(RentalBooking, on_delete=models.CASCADE, related_name="pricing_snapshot")
    days = models.PositiveIntegerField()
    daily_rate = models.DecimalField(max_digits=12, decimal_places=0)
    weekly_rate = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True)
    monthly_rate = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True)
    rental_subtotal = models.DecimalField(max_digits=12, decimal_places=0)
    chauffeur_days = models.PositiveIntegerField(default=0)
    chauffeur_daily_fee = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    chauffeur_fee = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    deposit_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    total_amount = models.DecimalField(max_digits=12, decimal_places=0)
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    commission_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    currency = models.CharField(max_length=3, default="RWF")
    breakdown = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Price snapshot for {self.booking.reference}"


class RentalBookingStatusHistory(models.Model):
    booking = models.ForeignKey(RentalBooking, on_delete=models.CASCADE, related_name="status_history")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, choices=RentalBooking.Status.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="rental_status_changes"
    )
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "rental booking status histories"

    def __str__(self):
        return f"{self.booking.reference}: {self.from_status or 'new'} -> {self.to_status}"


class RentalCancellation(models.Model):
    class Reason(models.TextChoices):
        CUSTOMER_CHANGE_OF_PLAN = "customer_change_of_plan", "Customer changed plans"
        PROVIDER_UNAVAILABLE = "provider_unavailable", "Provider or vehicle unavailable"
        PAYMENT_FAILED = "payment_failed", "Payment failed"
        OTHER = "other", "Other"

    class ActorRole(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        PROVIDER = "provider", "Provider"
        ADMIN = "admin", "Administrator"
        SYSTEM = "system", "System"

    booking = models.OneToOneField(RentalBooking, on_delete=models.CASCADE, related_name="cancellation")
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="rental_cancellations"
    )
    cancelled_by_role = models.CharField(max_length=12, choices=ActorRole.choices)
    reason = models.CharField(max_length=30, choices=Reason.choices, default=Reason.CUSTOMER_CHANGE_OF_PLAN)
    note = models.TextField(blank=True)
    days_before_start = models.IntegerField(default=0)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    policy_note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Cancellation of {self.booking.reference}"


class RentalIncident(models.Model):
    class Status(models.TextChoices):
        REPORTED = "reported", "Reported"
        UNDER_REVIEW = "under_review", "Under review"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    booking = models.ForeignKey(RentalBooking, on_delete=models.CASCADE, related_name="incidents")
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="reported_rental_incidents")
    title = models.CharField(max_length=120)
    description = models.TextField()
    photo = models.ImageField(upload_to="rental_incidents/", blank=True, null=True)
    provider_statement = models.TextField(blank=True)
    customer_statement = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REPORTED, db_index=True)
    resolution_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.booking.reference}: {self.title}"


class RentalExtension(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    booking = models.ForeignKey(RentalBooking, on_delete=models.CASCADE, related_name="extensions")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="rental_extension_requests")
    new_end_date = models.DateField()
    reason = models.TextField(blank=True)
    additional_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="decided_rental_extensions")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.booking.reference} extension to {self.new_end_date} ({self.status})"


class RentalAgreement(models.Model):
    booking = models.OneToOneField(RentalBooking, on_delete=models.CASCADE, related_name="agreement")
    terms = models.TextField(blank=True)
    customer_acknowledged = models.BooleanField(default=False)
    provider_acknowledged = models.BooleanField(default=False)
    customer_acknowledged_at = models.DateTimeField(null=True, blank=True)
    provider_acknowledged_at = models.DateTimeField(null=True, blank=True)
    pdf = models.FileField(upload_to="rental_agreements/", blank=True, null=True)

    def __str__(self):
        return f"Agreement for {self.booking.reference}"
