"""Custom user model and profile.

Authentication uses e-mail instead of a username. `role` is the primary
capability; capability checks also consider linked provider/driver records so
one account can act in several roles where authorised.
"""
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Role(models.TextChoices):
    CUSTOMER = "customer", "Customer"
    PROVIDER = "provider", "Provider"
    DRIVER = "driver", "Driver"
    ADMIN = "admin", "Administrator"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("An e-mail address is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.CUSTOMER)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("role", Role.ADMIN)
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("full_name", "Administrator")
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Platform user. `email` is the unique login identifier."""

    username = None
    email = models.EmailField("e-mail address", unique=True)
    phone = models.CharField(max_length=20, blank=True, null=True, unique=True)
    full_name = models.CharField(max_length=150)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CUSTOMER)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]
    EMAIL_FIELD = "email"

    objects = UserManager()

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return f"{self.full_name or self.email} <{self.email}>"

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def get_full_name(self):
        return self.full_name or self.email

    def get_short_name(self):
        return (self.full_name or self.email).split(" ")[0]

    # ----------------------------- capabilities --------------------------- #
    @property
    def is_platform_admin(self) -> bool:
        return bool(self.is_superuser or self.is_staff or self.role == Role.ADMIN)

    @property
    def is_customer(self) -> bool:
        return self.has_capability(Role.CUSTOMER)

    @property
    def is_provider_user(self) -> bool:
        return self.has_capability(Role.PROVIDER)

    def has_capability(self, capability: str) -> bool:
        """True when the account may act as the given capability."""
        if self.is_platform_admin:
            return True
        if self.role == capability:
            return True
        if capability == Role.PROVIDER:
            return hasattr(self, "provider_profile")
        if capability == Role.DRIVER:
            return self.driver_profiles.exists()
        return False

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("accounts:profile")


class UserProfile(TimeStampedModel):
    """Personal information kept separate from authentication data."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    national_id = models.CharField(
        max_length=32, blank=True, help_text="Private. Visible to platform administrators only."
    )
    avatar = models.ImageField(upload_to="avatars/%Y/%m/", blank=True, null=True)
    district = models.ForeignKey(
        "locations.District", null=True, blank=True, on_delete=models.SET_NULL, related_name="resident_profiles"
    )
    sector = models.ForeignKey(
        "locations.Sector", null=True, blank=True, on_delete=models.SET_NULL, related_name="resident_profiles"
    )
    address = models.CharField(max_length=255, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    phone_verified = models.BooleanField(default=False)
    email_verified = models.BooleanField(default=False)
    preferred_language = models.CharField(max_length=8, blank=True, default="", help_text="Preferred interface language code.")

    def __str__(self):
        return f"Profile of {self.user}"


class IdentityVerification(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="identity_verifications")
    document_type = models.CharField(max_length=40, choices=[("national_id", "National ID"), ("passport", "Passport"), ("driving_licence", "Driving licence")])
    document_number = models.CharField(max_length=80, blank=True)
    document_file = models.FileField(upload_to="identity_documents/")
    expiry_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_identity_verifications")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.user}: {self.document_type} ({self.status})"

    @property
    def is_expired(self):
        return bool(self.expiry_date and self.expiry_date < timezone.now().date())


class LoyaltyAccount(models.Model):
    class Tier(models.TextChoices):
        BRONZE = "bronze", "Bronze"
        SILVER = "silver", "Silver"
        GOLD = "gold", "Gold"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="loyalty_account")
    referral_code = models.CharField(max_length=12, unique=True, blank=True, null=True)
    referred_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="referred_users")
    points = models.PositiveIntegerField(default=0)
    lifetime_points = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Loyalty: {self.user.email} ({self.points} points)"

    @property
    def tier(self) -> str:
        if self.lifetime_points >= 5000:
            return self.Tier.GOLD
        if self.lifetime_points >= 1000:
            return self.Tier.SILVER
        return self.Tier.BRONZE

    @property
    def tier_label(self) -> str:
        return dict(self.Tier.choices)[self.tier]

    @property
    def discount_percent(self) -> int:
        return {self.Tier.BRONZE: 0, self.Tier.SILVER: 5, self.Tier.GOLD: 10}[self.tier]

    @property
    def next_tier_points(self):
        if self.tier == self.Tier.BRONZE:
            return max(1000 - self.lifetime_points, 0)
        if self.tier == self.Tier.SILVER:
            return max(5000 - self.lifetime_points, 0)
        return 0


class LoyaltyTransaction(models.Model):
    account = models.ForeignKey(LoyaltyAccount, on_delete=models.CASCADE, related_name="transactions")
    points = models.IntegerField()
    reason = models.CharField(max_length=120)
    reference = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.account.user.email}: {self.points:+d} ({self.reason})"


class Referral(models.Model):
    """A referral link between two users."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        REWARDED = "rewarded", "Rewarded"

    referrer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="referrals_made")
    referred = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="referral_received")
    code = models.CharField(max_length=12)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    rewarded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.referrer.email} -> {self.referred.email} ({self.status})"
