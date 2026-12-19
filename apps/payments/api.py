from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Payment


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_payments(request):
    qs = Payment.objects.filter(payer=request.user).order_by("-created_at")[:50]
    return Response(
        [
            {
                "reference": p.reference,
                "purpose": p.purpose,
                "amount": str(p.amount),
                "currency": p.currency,
                "status": p.status,
                "created_at": p.created_at,
            }
            for p in qs
        ]
    )
