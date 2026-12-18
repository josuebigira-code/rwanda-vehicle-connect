"""Organization (corporate / institutional) accounts - architecture ready.

The MVP stores organizations, members, multi-vehicle requests and quotations.
Corporate billing, staff permissions and fleet management build on these models.
"""
from django.conf import settings
from django.db import models
from django.utils.text import slugify

from apps.core.models import TimeStampedModel


class Organization(TimeStampedModel):
    class Type(models.TextChoices):
        SCHOOL = "school", "School"
        NGO = "ngo", "NGO"
        COMPANY = "company", "Company"
        INSTITUTION = "institution", "Institution"
        GOVERNMENT = "government", "Government organization"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=200, unique=True, blank=True)
    org_type = models.CharField(max_length=20, choices=Type.choices, default=Type.COMPANY)
    registration_number = models.CharField(max_length=60, blank=True)
    district = models.ForeignKey("locations.District", null=True, blank=True, on_delete=models.SET_NULL, related_name="organizations")
    address = models.CharField(max_length=255, blank=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:180] or "organization"
            slug, counter = base, 1
            while Organization.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                counter += 1
                slug = f"{base}-{counter}"
            self.slug = slug
        super().save(*args, **kwargs)


class OrganizationMember(TimeStampedModel):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        ADMIN = "admin", "Administrator"
        MANAGER = "manager", "Travel manager"
        MEMBER = "member", "Member"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="organization_memberships")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.MEMBER)
    can_book = models.BooleanField(default=True)
    can_view_invoices = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "user"], name="uniq_org_member")]

    def __str__(self):
        return f"{self.user.email} @ {self.organization.name} ({self.role})"


class VehicleRequest(TimeStampedModel):
    """Bulk/multi-vehicle request for quotations (future corporate flow)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        QUOTED = "quoted", "Quoted"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="vehicle_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="organization_requests")
    purpose = models.CharField(max_length=200)
    vehicle_category = models.ForeignKey("vehicles.VehicleCategory", null=True, blank=True, on_delete=models.SET_NULL, related_name="organization_requests")
    quantity = models.PositiveSmallIntegerField(default=1)
    start_date = models.DateField()
    end_date = models.DateField()
    pickup_district = models.ForeignKey("locations.District", null=True, blank=True, on_delete=models.SET_NULL, related_name="organization_requests")
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.organization.name}: {self.purpose} ({self.quantity} vehicle(s))"


class Quotation(TimeStampedModel):
    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    vehicle_request = models.ForeignKey(VehicleRequest, on_delete=models.CASCADE, related_name="quotations")
    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="quotations")
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    currency = models.CharField(max_length=3, default="RWF")
    valid_until = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED, db_index=True)

    class Meta:
        ordering = ["amount"]

    def __str__(self):
        return f"Quotation {self.amount} {self.currency} by {self.provider.display_name}"
