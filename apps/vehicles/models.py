"""Vehicle listings, images, documents, prices and availability blocks."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.core.storage import private_document_storage
from apps.core.validators import MAX_DOCUMENT_SIZE, MAX_IMAGE_SIZE, validate_image_file


class VehicleCategory(TimeStampedModel):
    name = models.CharField(max_length=60, unique=True)
    slug = models.SlugField(max_length=80, unique=True)
    icon = models.CharField(max_length=60, default="bi-car-front", help_text="Bootstrap Icons class name.")
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "vehicle categories"

    def __str__(self):
        return self.name


class VehicleQuerySet(models.QuerySet):
    def listable(self):
        """Publicly visible, approved listings from verified providers."""
        return self.filter(
            status=Vehicle.Status.ACTIVE,
            provider__status="verified",
            provider__user__is_active=True,
            category__is_active=True,
        )


class Vehicle(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Pending review"
        ACTIVE = "active", "Active"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"
        ARCHIVED = "archived", "Archived"

    class Transmission(models.TextChoices):
        MANUAL = "manual", "Manual"
        AUTOMATIC = "automatic", "Automatic"

    class Fuel(models.TextChoices):
        PETROL = "petrol", "Petrol"
        DIESEL = "diesel", "Diesel"
        HYBRID = "hybrid", "Hybrid"
        ELECTRIC = "electric", "Electric"

    class Arrangement(models.TextChoices):
        SELF_DRIVE = "self_drive", "Self-drive"
        CHAUFFEUR = "chauffeur", "Chauffeur-driven"
        BOTH = "both", "Self-drive or chauffeur-driven"

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="vehicles")
    category = models.ForeignKey(VehicleCategory, on_delete=models.PROTECT, related_name="vehicles")
    make = models.CharField(max_length=60)
    model = models.CharField(max_length=60)
    year = models.PositiveSmallIntegerField(null=True, blank=True)
    registration_number = models.CharField(max_length=20)
    color = models.CharField(max_length=40, blank=True)
    seats = models.PositiveSmallIntegerField()
    doors = models.PositiveSmallIntegerField(null=True, blank=True)
    transmission = models.CharField(max_length=12, choices=Transmission.choices, default=Transmission.MANUAL)
    fuel_type = models.CharField(max_length=12, choices=Fuel.choices, default=Fuel.PETROL)
    arrangement = models.CharField(max_length=12, choices=Arrangement.choices, default=Arrangement.SELF_DRIVE)

    daily_price = models.DecimalField("daily price (RWF)", max_digits=12, decimal_places=0)
    weekly_price = models.DecimalField("weekly price (RWF)", max_digits=12, decimal_places=0, null=True, blank=True)
    monthly_price = models.DecimalField("monthly price (RWF)", max_digits=12, decimal_places=0, null=True, blank=True)
    chauffeur_daily_fee = models.DecimalField(
        "chauffeur fee per day (RWF)", max_digits=12, decimal_places=0, default=0
    )
    deposit_amount = models.DecimalField("refundable deposit (RWF)", max_digits=12, decimal_places=0, default=0)

    district = models.ForeignKey("locations.District", on_delete=models.PROTECT, related_name="vehicles")
    sector = models.ForeignKey("locations.Sector", null=True, blank=True, on_delete=models.SET_NULL, related_name="vehicles")
    place = models.ForeignKey("locations.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="vehicles")
    pickup_address = models.CharField(max_length=255, blank=True)

    description = models.TextField(blank=True)
    features = models.TextField(blank=True, help_text="Comma-separated list, e.g. Air conditioning, GPS, Child seat")

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    is_verified = models.BooleanField(default=False, help_text="Set when an administrator approves the listing.")
    instant_booking = models.BooleanField(
        default=True, help_text="Confirm bookings immediately when the vehicle is available."
    )
    is_featured = models.BooleanField(default=False)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="approved_vehicles"
    )
    rejection_reason = models.TextField(blank=True)
    rating_average = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    rating_count = models.PositiveIntegerField(default=0)
    total_trips = models.PositiveIntegerField(default=0)

    objects = VehicleQuerySet.as_manager()

    class Meta:
        ordering = ["-is_featured", "-created_at"]
        indexes = [
            models.Index(fields=["status", "district"]),
            models.Index(fields=["category", "status"]),
            models.Index(fields=["provider", "status"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(daily_price__gt=0), name="vehicle_daily_price_positive"),
            models.CheckConstraint(condition=Q(seats__gt=0), name="vehicle_seats_positive"),
            models.CheckConstraint(
                condition=Q(weekly_price__isnull=True) | Q(weekly_price__gte=0), name="vehicle_weekly_price_valid"
            ),
            models.CheckConstraint(
                condition=Q(monthly_price__isnull=True) | Q(monthly_price__gte=0), name="vehicle_monthly_price_valid"
            ),
        ]

    def __str__(self):
        return f"{self.make} {self.model} ({self.registration_number})"

    def get_absolute_url(self):
        return reverse("vehicles:detail", args=[self.pk])

    def clean(self):
        if self.sector_id and self.district_id and self.sector.district_id != self.district_id:
            raise ValidationError({"sector": "The sector must belong to the chosen district."})

    @property
    def title(self):
        return f"{self.make} {self.model}"

    @property
    def primary_image(self):
        images = list(self.images.all())
        for image in images:
            if image.is_primary:
                return image
        return images[0] if images else None

    @property
    def supports_self_drive(self) -> bool:
        return self.arrangement in (self.Arrangement.SELF_DRIVE, self.Arrangement.BOTH)

    @property
    def supports_chauffeur(self) -> bool:
        return self.arrangement in (self.Arrangement.CHAUFFEUR, self.Arrangement.BOTH)

    @property
    def is_public(self) -> bool:
        return self.status == self.Status.ACTIVE and self.provider.is_verified

    @property
    def feature_list(self):
        return [f.strip() for f in (self.features or "").split(",") if f.strip()]

    @property
    def location_label(self):
        if self.place_id:
            return f"{self.place.name}, {self.district.name}"
        return self.district.name


class VehicleImage(TimeStampedModel):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(
        upload_to="vehicles/%Y/%m/",
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]), validate_image_file],
    )
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)
    alt_text = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["-is_primary", "sort_order", "id"]

    def __str__(self):
        return f"Image for {self.vehicle}"

    def clean(self):
        if self.image and self.image.size > MAX_IMAGE_SIZE:
            raise ValidationError({"image": "Images must be 5 MB or smaller."})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_primary:
            VehicleImage.objects.filter(vehicle_id=self.vehicle_id).exclude(pk=self.pk).update(is_primary=False)
        elif not VehicleImage.objects.filter(vehicle_id=self.vehicle_id, is_primary=True).exists():
            VehicleImage.objects.filter(pk=self.pk).update(is_primary=True)


class VehicleDocument(TimeStampedModel):
    class Type(models.TextChoices):
        REGISTRATION_CERTIFICATE = "registration_certificate", "Registration certificate"
        INSURANCE = "insurance", "Insurance certificate"
        INSPECTION = "inspection", "Technical inspection certificate"
        LOGBOOK = "logbook", "Logbook / proof of ownership"
        OTHER = "other", "Other document"

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", "Pending review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="documents")
    doc_type = models.CharField(max_length=40, choices=Type.choices)
    title = models.CharField(max_length=150, blank=True)
    file = models.FileField(
        upload_to="vehicle_docs/%Y/%m/",
        storage=private_document_storage,
        validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png"]), validate_image_file],
    )
    document_number = models.CharField(max_length=60, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=ReviewStatus.choices, default=ReviewStatus.PENDING)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="verified_vehicle_documents"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_doc_type_display()} for {self.vehicle}"

    def clean(self):
        if self.file and self.file.size > MAX_DOCUMENT_SIZE:
            raise ValidationError({"file": "Documents must be 5 MB or smaller."})

    @property
    def is_expired(self) -> bool:
        return bool(self.expiry_date and self.expiry_date < timezone.localdate())


class VehiclePrice(TimeStampedModel):
    """Canonical per-period prices used by the pricing engine."""

    class Period(models.TextChoices):
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="prices")
    period = models.CharField(max_length=10, choices=Period.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=0)

    class Meta:
        ordering = ["vehicle", "period"]
        constraints = [
            models.UniqueConstraint(fields=["vehicle", "period"], name="uniq_price_per_vehicle_period"),
            models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_price_positive"),
        ]

    def __str__(self):
        return f"{self.vehicle}: {self.period} = {self.amount} RWF"


class VehicleAvailability(TimeStampedModel):
    """Provider-blocked date ranges (maintenance, private use, etc.)."""

    class Reason(models.TextChoices):
        MAINTENANCE = "maintenance", "Maintenance or repair"
        MANUAL_BLOCK = "manual_block", "Blocked by provider"
        OTHER = "other", "Other"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="availability_blocks")
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.CharField(max_length=20, choices=Reason.choices, default=Reason.MANUAL_BLOCK)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(condition=Q(end_date__gte=models.F("start_date")), name="availability_end_after_start"),
        ]
        indexes = [models.Index(fields=["vehicle", "start_date", "end_date"])]

    def __str__(self):
        return f"{self.vehicle}: {self.start_date} - {self.end_date}"


class SavedVehicle(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_vehicles")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="saved_by")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["user", "vehicle"], name="uniq_saved_vehicle_per_user")]

    def __str__(self):
        return f"{self.user.email} saved {self.vehicle}"


class VehicleInsurance(TimeStampedModel):
    class Cover(models.TextChoices):
        COMPREHENSIVE = "comprehensive", "Comprehensive"
        THIRD_PARTY = "third_party", "Third-party liability"
        OTHER = "other", "Other"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="insurances")
    insurer = models.CharField(max_length=120)
    policy_number = models.CharField(max_length=80)
    cover_type = models.CharField(max_length=20, choices=Cover.choices, default=Cover.COMPREHENSIVE)
    start_date = models.DateField()
    expiry_date = models.DateField()
    premium = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True)
    document = models.FileField(upload_to="insurance_docs/%Y/%m/", blank=True, null=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-expiry_date"]

    def __str__(self):
        return f"{self.insurer} policy {self.policy_number} for {self.vehicle}"

    @property
    def is_expired(self) -> bool:
        return self.expiry_date < timezone.localdate()

    @property
    def days_to_expiry(self) -> int:
        return (self.expiry_date - timezone.localdate()).days

    @property
    def is_expiring_soon(self) -> bool:
        return not self.is_expired and self.days_to_expiry <= 30


class VehicleMaintenance(TimeStampedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="maintenance_records")
    service_type = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    scheduled_date = models.DateField()
    completed_date = models.DateField(null=True, blank=True)
    cost = models.DecimalField(max_digits=12, decimal_places=0, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    blocks_availability = models.BooleanField(default=True)

    class Meta:
        ordering = ["-scheduled_date"]

    def __str__(self):
        return f"{self.vehicle}: {self.service_type} ({self.status})"
