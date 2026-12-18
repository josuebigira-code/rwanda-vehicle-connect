"""Route request services.

A route request is demand information only. It never creates a trip or a
confirmed booking.
"""
from django.urls import reverse
from django.utils import timezone

from .models import RouteRequest, RouteRequestInterest


class RouteRequestError(Exception):
    pass


def create_route_request(*, customer, origin, destination, travel_date, preferred_time=None, passengers=1, message=""):
    if origin.pk == destination.pk:
        raise RouteRequestError("The origin and destination must be different places.")
    if travel_date < timezone.localdate():
        raise RouteRequestError("The travel date cannot be in the past.")
    if not 1 <= int(passengers) <= 10:
        raise RouteRequestError("Number of passengers must be between 1 and 10.")
    return RouteRequest.objects.create(
        customer=customer,
        origin=origin,
        destination=destination,
        travel_date=travel_date,
        preferred_time=preferred_time or None,
        passengers=int(passengers),
        message=message.strip(),
    )


def express_interest(route_request: RouteRequest, provider, message: str = "") -> RouteRequestInterest:
    """A verified provider signals they can serve the request."""
    if not provider.is_verified:
        raise RouteRequestError("Only verified providers can respond to route requests.")
    if route_request.customer_id == provider.user_id:
        raise RouteRequestError("This is your own request.")
    if route_request.status != RouteRequest.Status.OPEN:
        raise RouteRequestError("This route request is no longer open.")
    interest, created = RouteRequestInterest.objects.get_or_create(
        route_request=route_request, provider=provider, defaults={"message": message.strip()}
    )
    if not created and message.strip():
        interest.message = message.strip()
        interest.save(update_fields=["message"])
    if created:
        from apps.notifications.services import notify

        notify(
            route_request.customer,
            kind="booking",
            title=f"Provider interested: {route_request.origin.name} → {route_request.destination.name}",
            body=(
                f"{provider.display_name} can serve your route request for {route_request.travel_date:%d %b %Y}. "
                "This is not a booking. The provider may publish a scheduled trip that you can book."
                + (f" Message: {message.strip()}" if message.strip() else "")
            ),
            url=reverse("route_requests:detail", args=[route_request.pk]),
        )
    return interest


def close_route_request(route_request: RouteRequest, user) -> RouteRequest:
    if not (user.is_platform_admin or user.pk == route_request.customer_id):
        raise RouteRequestError("You can only close your own route requests.")
    if route_request.status != RouteRequest.Status.OPEN:
        raise RouteRequestError("This request is already closed.")
    route_request.status = RouteRequest.Status.CLOSED
    route_request.save(update_fields=["status", "updated_at"])
    return route_request


def expire_past_requests() -> int:
    return RouteRequest.objects.filter(status=RouteRequest.Status.OPEN, travel_date__lt=timezone.localdate()).update(
        status=RouteRequest.Status.EXPIRED, updated_at=timezone.now()
    )
