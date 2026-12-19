from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import PlatformSetting

API_VERSION = "v1"


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def api_root(request):
    """API entry point: version and documentation links (no secrets)."""
    return Response(
        {
            "name": "Rwanda Vehicle Connect API",
            "version": API_VERSION,
            "latest": request.build_absolute_uri("/api/v1/"),
            "docs": request.build_absolute_uri("/api/docs/"),
            "schema": request.build_absolute_uri("/api/schema/"),
            "endpoints": [
                "/api/v1/info/",
                "/api/v1/vehicles/",
                "/api/v1/transport/",
                "/api/v1/rentals/",
                "/api/v1/notifications/",
                "/api/v1/payments/",
            ],
        }
    )


@extend_schema(responses={200: OpenApiTypes.OBJECT})
@api_view(["GET"])
@permission_classes([AllowAny])
def platform_info(request):
    """Public platform configuration used by clients (never secrets)."""
    settings_qs = PlatformSetting.objects.filter(is_public=True)
    return Response(
        {
            "name": "Rwanda Vehicle Connect",
            "api_version": API_VERSION,
            "currency": "RWF",
            "timezone": "Africa/Kigali",
            "settings": {s.key: s.typed_value for s in settings_qs},
        }
    )
