from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Notification


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def unread_notifications(request):
    qs = Notification.objects.filter(user=request.user, is_read=False)
    return Response(
        {
            "count": qs.count(),
            "items": list(qs.values("id", "kind", "title", "body", "url", "created_at")[:10]),
        }
    )
