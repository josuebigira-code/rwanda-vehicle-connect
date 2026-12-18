from django.contrib.auth import get_user_model
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import PlatformSetting


@api_view(["GET"])
@permission_classes([AllowAny])
def platform_info(request):
    """Public platform configuration used by clients (never secrets)."""
    settings_qs = PlatformSetting.objects.filter(is_public=True)
    return Response(
        {
            "name": "Rwanda Vehicle Connect",
            "currency": "RWF",
            "timezone": "Africa/Kigali",
            "settings": {s.key: s.typed_value for s in settings_qs},
        }
    )
