"""Reviews left after completed rentals or trips, plus cached rating aggregates."""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Review(TimeStampedModel):
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reviews")
    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="reviews")
    vehicle = models.ForeignKey("vehicles.Vehicle", null=True, blank=True, on_delete=models.SET_NULL, related_name="reviews")
    rental_booking = models.OneToOneField(
        "rentals.RentalBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="review"
    )
    passenger_booking = models.OneToOneField(
        "shared_transport.PassengerBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="review"
    )
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField(max_length=150, blank=True)
    comment = models.TextField(blank=True)
    is_published = models.BooleanField(default=True)
    provider_reply = models.TextField(blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["provider", "is_published"]), models.Index(fields=["vehicle", "is_published"])]
        constraints = [
            models.CheckConstraint(condition=Q(rating__gte=1, rating__lte=5), name="review_rating_1_to_5"),
            models.CheckConstraint(
                condition=Q(rental_booking__isnull=False) | Q(passenger_booking__isnull=False),
                name="review_linked_to_booking",
            ),
            models.UniqueConstraint(
                fields=["rental_booking"], condition=Q(rental_booking__isnull=False), name="uniq_review_per_rental_booking"
            ),
            models.UniqueConstraint(
                fields=["passenger_booking"],
                condition=Q(passenger_booking__isnull=False),
                name="uniq_review_per_passenger_booking",
            ),
        ]

    def __str__(self):
        return f"{self.rating}/5 by {self.author.email} for {self.provider.display_name}"


class Rating(TimeStampedModel):
    """Cached aggregate rating for a provider or a specific vehicle."""

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="ratings")
    vehicle = models.ForeignKey("vehicles.Vehicle", null=True, blank=True, on_delete=models.CASCADE, related_name="ratings")
    average = models.DecimalField(max_digits=3, decimal_places=2, default=0)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["provider"]), models.Index(fields=["vehicle"])]

    def __str__(self):
        target = self.vehicle or self.provider
        return f"{target}: {self.average} ({self.count})"
