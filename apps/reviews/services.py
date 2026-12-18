"""Review submission and rating recalculation."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Avg, Count
from django.utils import timezone

from apps.core.services import log_audit
from .models import Rating, Review


class ReviewError(Exception):
    pass


def _recalculate(provider, vehicle=None):
    qs = Review.objects.filter(provider=provider, is_published=True)
    if vehicle is not None:
        qs = qs.filter(vehicle=vehicle)
    stats = qs.aggregate(average=Avg("rating"), count=Count("pk"))
    count = stats["count"] or 0
    average = Decimal("0.00") if not count else Decimal(str(stats["average"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    Rating.objects.filter(provider=provider, vehicle=vehicle).update(average=average, count=count, updated_at=timezone.now())
    if not Rating.objects.filter(provider=provider, vehicle=vehicle).exists():
        Rating.objects.create(provider=provider, vehicle=vehicle, average=average, count=count)
    if vehicle is not None:
        vehicle.rating_average = average if count else None
        vehicle.rating_count = count
        vehicle.save(update_fields=["rating_average", "rating_count", "updated_at"])
    else:
        provider.rating_average = average if count else None
        provider.rating_count = count
        provider.save(update_fields=["rating_average", "rating_count", "updated_at"])
    return average, count


def refresh_ratings(provider, vehicle=None):
    """Recalculate provider rating and, when given, vehicle rating."""
    _recalculate(provider)
    if vehicle is not None:
        _recalculate(provider, vehicle)


@transaction.atomic
def submit_rental_review(rental_booking, author, rating, title="", comment=""):
    from apps.rentals.models import RentalBooking

    booking = RentalBooking.objects.select_for_update().select_related("provider", "vehicle", "customer").get(pk=rental_booking.pk)
    if booking.customer_id != author.pk:
        raise ReviewError("You can only review your own bookings.")
    if booking.status != RentalBooking.Status.COMPLETED:
        raise ReviewError("You can review a rental only after it is completed.")
    if Review.objects.filter(rental_booking=booking).exists():
        raise ReviewError("You already reviewed this booking.")
    rating = int(rating)
    if not 1 <= rating <= 5:
        raise ReviewError("Choose a rating from 1 to 5 stars.")
    review = Review.objects.create(
        author=author,
        provider=booking.provider,
        vehicle=booking.vehicle,
        rental_booking=booking,
        rating=rating,
        title=title.strip()[:150],
        comment=comment.strip(),
    )
    refresh_ratings(booking.provider, booking.vehicle)
    log_audit(author, "review.created", target=review, description=f"{rating}/5 for {booking.provider.display_name}")
    return review


@transaction.atomic
def submit_passenger_review(passenger_booking, author, rating, title="", comment=""):
    from apps.shared_transport.models import PassengerBooking

    booking = (
        PassengerBooking.objects.select_for_update()
        .select_related("provider", "customer", "trip", "trip__provider")
        .get(pk=passenger_booking.pk)
    )
    if booking.customer_id != author.pk:
        raise ReviewError("You can only review your own bookings.")
    if booking.status != PassengerBooking.Status.COMPLETED:
        raise ReviewError("You can review a trip only after it is completed.")
    if Review.objects.filter(passenger_booking=booking).exists():
        raise ReviewError("You already reviewed this booking.")
    rating = int(rating)
    if not 1 <= rating <= 5:
        raise ReviewError("Choose a rating from 1 to 5 stars.")
    provider = booking.trip.provider
    review = Review.objects.create(
        author=author,
        provider=provider,
        passenger_booking=booking,
        rating=rating,
        title=title.strip()[:150],
        comment=comment.strip(),
    )
    refresh_ratings(provider, None)
    log_audit(author, "review.created", target=review, description=f"{rating}/5 for {provider.display_name}")
    return review


def reply_to_review(review: Review, provider_user, reply: str):
    if review.provider.user_id != provider_user.pk:
        raise ReviewError("Only the provider can reply to this review.")
    if not reply.strip():
        raise ReviewError("Write a reply before sending.")
    review.provider_reply = reply.strip()
    review.replied_at = timezone.now()
    review.save(update_fields=["provider_reply", "replied_at", "updated_at"])
    return review
