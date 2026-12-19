from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .services import search_vehicles


def serialize_vehicle(vehicle):
    image = vehicle.primary_image
    return {
        "id": vehicle.pk,
        "title": vehicle.title,
        "category": vehicle.category.name,
        "make": vehicle.make,
        "model": vehicle.model,
        "year": vehicle.year,
        "seats": vehicle.seats,
        "arrangement": vehicle.arrangement,
        "daily_price": str(vehicle.daily_price),
        "currency": "RWF",
        "district": vehicle.district.name,
        "location": vehicle.location_label,
        "provider": vehicle.provider.display_name,
        "provider_verified": vehicle.provider.is_verified,
        "rating": str(vehicle.rating_average) if vehicle.rating_average is not None else None,
        "image": image.image.url if image else None,
        "url": vehicle.get_absolute_url(),
    }


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def vehicle_list(request):
    qs, date_info = search_vehicles(request.GET)
    items = [serialize_vehicle(v) for v in qs[:60]]
    return Response({"count": len(items), "date_error": date_info.get("date_error", ""), "results": items})


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def vehicle_detail(request, pk):
    from django.shortcuts import get_object_or_404

    from .models import Vehicle

    vehicle = get_object_or_404(Vehicle.objects.listable().select_related("category", "district", "place", "provider").prefetch_related("images"), pk=pk)
    data = serialize_vehicle(vehicle)
    data["description"] = vehicle.description
    data["weekly_price"] = str(vehicle.weekly_price) if vehicle.weekly_price else None
    data["monthly_price"] = str(vehicle.monthly_price) if vehicle.monthly_price else None
    data["instant_booking"] = vehicle.instant_booking
    return Response(data)
