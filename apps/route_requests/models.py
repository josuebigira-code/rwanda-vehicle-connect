"""Passenger route requests (demand signals, NOT bookings)."""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse


class RouteRequest(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        FULFILLED = "fulfilled", "Fulfilled (provider published a trip)"
        CLOSED = "closed", "Closed"
        EXPIRED = "expired", "Expired"

    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="route_requests")
    origin = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="route_requests_from")
    destination = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="route_requests_to")
    travel_date = models.DateField(db_index=True)
    preferred_time = models.TimeField(null=True, blank=True)
    passengers = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(10)])
    message = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "travel_date"])]
        constraints = [
            models.CheckConstraint(condition=~Q(origin=models.F("destination")), name="route_request_origin_differs"),
        ]

    def __str__(self):
        return f"{self.origin.name} -> {self.destination.name} on {self.travel_date} ({self.status})"

    def get_absolute_url(self):
        return reverse("route_requests:detail", args=[self.pk])

    @property
    def can_close(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def is_expired(self) -> bool:
        from django.utils import timezone

        return self.travel_date < timezone.localdate()


class RouteRequestInterest(models.Model):
    """A verified provider saying they can serve a route request."""

    route_request = models.ForeignKey(RouteRequest, on_delete=models.CASCADE, related_name="interests")
    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="route_interests")
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["route_request", "provider"], name="uniq_interest_per_provider_request"),
        ]

    def __str__(self):
        return f"{self.provider.display_name} interested in request #{self.route_request_id}"
