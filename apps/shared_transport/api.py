from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import TransportTrip
from .services import release_expired_holds, search_trips


def serialize_trip(trip):
    return {
        "id": trip.pk,
        "origin": trip.route.origin.name,
        "destination": trip.route.destination.name,
        "departure_time": trip.departure_time,
        "expected_arrival_time": trip.effective_arrival_time,
        "provider": trip.provider.display_name,
        "provider_verified": trip.provider.is_verified,
        "vehicle": trip.vehicle.title if trip.vehicle else None,
        "fare": str(trip.fare),
        "currency": "RWF",
        "total_seats": trip.total_seats,
        "seats_remaining": trip.seats_remaining,
        "status": trip.status,
        "booking_deadline": trip.booking_deadline,
        "url": trip.get_absolute_url(),
    }


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def trip_list(request):
    qs, info = search_trips(request.GET)
    items = [serialize_trip(t) for t in qs[:60]]
    return Response({"count": len(items), "error": info.get("error", ""), "results": items})


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def trip_seats(request, pk):
    release_expired_holds()
    trip = TransportTrip.objects.filter(pk=pk).first()
    if trip is None:
        return Response({"detail": "Not found."}, status=404)
    return Response(
        {
            "trip": serialize_trip(trip),
            "is_bookable": trip.is_bookable,
            "seats": [{"number": s.seat_number, "label": s.display_label, "status": s.status} for s in trip.seats.all()],
        }
    )
