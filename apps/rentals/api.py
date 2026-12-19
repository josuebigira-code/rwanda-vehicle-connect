from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import RentalBooking


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_rentals(request):
    qs = RentalBooking.objects.filter(customer=request.user).select_related("vehicle", "provider")[:50]
    return Response(
        [
            {
                "reference": b.reference,
                "vehicle": b.vehicle.title,
                "provider": b.provider.display_name,
                "start_date": b.start_date,
                "end_date": b.end_date,
                "status": b.status,
                "total_amount": str(b.total_amount),
                "currency": b.currency,
            }
            for b in qs
        ]
    )
