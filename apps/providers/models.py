"""Provider profiles, verification workflow, credentials and drivers."""
from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.core.storage import private_document_storage
from apps.core.validators import validate_document_file


def unique_provider_slug(name: str, instance_pk=None) -> str:
    base = slugify(name)[:80] or "provider"
    slug = base
    counter = 1
    qs = ProviderProfile.objects.all()
    if instance_pk:
        qs = qs.exclude(pk=instance_pk)
    while qs.filter(slug=slug).exists():
        counter += 1
        slug = f"{base}-{counter}"
    return slug


class ProviderProfileQuerySet(models.QuerySet):
    def verified(self):
        return self.filter(status=ProviderProfile.Status.VERIFIED, user__is_active=True)

    def pending_review(self):
        return self.filter(status__in=[ProviderProfile.Status.PENDING, ProviderProfile.Status.UNDER_REVIEW])

    def publishable(self):
        return self.verified()


class ProviderProfile(TimeStampedModel):
    """A vehicle owner, rental business or transport operator."""

    class Category(models.TextChoices):
        INDIVIDUAL_OWNER = "individual_owner", "Individual vehicle owner"
        RENTAL_BUSINESS = "rental_business", "Car rental business"
        PRIVATE_TRANSPORT = "private_transport", "Private transport provider"
        TRANSPORT_COMPANY = "transport_company", "Transport company"
        TOUR_TRAVEL = "tour_travel", "Tour and travel company"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        UNDER_REVIEW = "under_review", "Under review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        SUSPENDED = "suspended", "Suspended"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="provider_profile")
    slug = models.SlugField(max_length=110, unique=True, blank=True)
    category = models.CharField(max_length=30, choices=Category.choices)
    business_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=20)
    email = models.EmailField()
    district = models.ForeignKey("locations.District", on_delete=models.PROTECT, related_name="providers")
    sector = models.ForeignKey("locations.Sector", null=True, blank=True, on_delete=models.SET_NULL, related_name="providers")
    address = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    verified_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_providers"
    )
    rejection_reason = models.TextField(blank=True)
    suspended_reason = models.TextField(blank=True)
    rating_average = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    rating_count = models.PositiveIntegerField(default=0)

    objects = ProviderProfileQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "district"]), models.Index(fields=["category"])]

    def __str__(self):
        return self.display_name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_provider_slug(self.business_name or self.user.full_name or "provider")
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.business_name or self.user.full_name

    @property
    def is_verified(self) -> bool:
        return self.status == self.Status.VERIFIED and self.user.is_active

    @property
    def can_publish(self) -> bool:
        """Only verified providers may publish services."""
        return self.is_verified

    @property
    def trust_score(self) -> int:
        """Simple 0-100 trust score from verification, reviews and completed work."""
        score = 0
        if self.is_verified:
            score += 40
        if self.verified_credentials().count() if hasattr(self, "verified_credentials") else self.credentials.filter(status="verified").count():
            score += min(20, self.credentials.filter(status="verified").count() * 5)
        if self.rating_average:
            score += int(float(self.rating_average) * 6)
        completed = self.rental_bookings.filter(status="completed").count()
        score += min(20, completed * 2)
        return min(100, score)

    @property
    def trust_level(self) -> str:
        s = self.trust_score
        if s >= 80:
            return "high"
        if s >= 50:
            return "medium"
        return "basic"

    def get_absolute_url(self):
        return reverse("providers:detail", args=[self.slug])


class ProviderCredential(TimeStampedModel):
    """Private identity / licence document uploaded by a provider."""

    class Type(models.TextChoices):
        NATIONAL_ID = "national_id", "National ID / Passport"
        DRIVER_LICENCE = "driver_licence", "Driving licence"
        BUSINESS_REGISTRATION = "business_registration", "Business registration certificate"
        TRANSPORT_LICENSE = "transport_license", "Passenger transport licence"
        TAX_CLEARANCE = "tax_clearance", "Tax clearance certificate"
        INSURANCE = "insurance", "Insurance certificate"
        OTHER = "other", "Other document"

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", "Pending review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="credentials")
    credential_type = models.CharField(max_length=30, choices=Type.choices)
    title = models.CharField(max_length=150)
    document = models.FileField(
        upload_to="provider_docs/%Y/%m/",
        storage=private_document_storage,
        validators=[FileExtensionValidator(["pdf", "jpg", "jpeg", "png"]), validate_document_file],
    )
    document_number = models.CharField(max_length=60, blank=True)
    issued_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=ReviewStatus.choices, default=ReviewStatus.PENDING)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="verified_credentials"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.title} ({self.provider.display_name})"

    @property
    def is_expired(self) -> bool:
        return bool(self.expiry_date and self.expiry_date < timezone.localdate())

    @property
    def days_until_expiry(self):
        if not self.expiry_date:
            return None
        return (self.expiry_date - timezone.localdate()).days


class ProviderVerification(TimeStampedModel):
    """Status transition record of the verification workflow."""

    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="verifications")
    from_status = models.CharField(max_length=20, choices=ProviderProfile.Status.choices)
    to_status = models.CharField(max_length=20, choices=ProviderProfile.Status.choices)
    acted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="provider_verifications"
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.provider.display_name}: {self.from_status} -> {self.to_status}"


class Driver(TimeStampedModel):
    """A driver managed by a provider (for chauffeur rentals and passenger trips)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        SUSPENDED = "suspended", "Suspended"

    provider = models.ForeignKey(ProviderProfile, on_delete=models.CASCADE, related_name="drivers")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="driver_profiles"
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20)
    licence_number = models.CharField(max_length=60)
    licence_expiry = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return f"{self.full_name} ({self.provider.display_name})"

    @property
    def licence_is_valid(self) -> bool:
        if not self.licence_expiry:
            return True
        return self.licence_expiry >= timezone.localdate()

    @property
    def is_available(self) -> bool:
        return self.status == self.Status.ACTIVE and self.licence_is_valid
