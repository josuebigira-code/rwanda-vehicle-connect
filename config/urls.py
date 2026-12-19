from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve as serve_media

from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)

urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),
    path("admin/", admin.site.urls),
    path("", include("apps.core.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("locations/", include("apps.locations.urls")),
    path("vehicles/", include("apps.vehicles.urls")),
    path("rentals/", include("apps.rentals.urls")),
    path("transport/", include("apps.shared_transport.urls")),
    path("route-requests/", include("apps.route_requests.urls")),
    path("providers/", include("apps.providers.urls")),
    path("payments/", include("apps.payments.urls")),
    path("messaging/", include("apps.messaging.urls")),
    path("notifications/", include("apps.notifications.urls")),
    path("reviews/", include("apps.reviews.urls")),
    path("dashboard/", include("apps.dashboard.urls")),
    # API documentation and versioned routes.
    path("api/schema/", SpectacularAPIView.as_view(), name="api_schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="api_schema"), name="api_docs"),
    path("api/redoc/", SpectacularRedocView.as_view(url_name="api_schema"), name="api_redoc"),
    path("api/v1/", include("config.api_urls")),
    # Legacy alias without the version prefix. Keep for existing clients.
    path("api/", include("config.api_urls")),
]

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"

# Serve user-uploaded media from local disk when no external storage is set.
# In production with STORAGE_BACKEND=s3, files are served by S3/R2 directly,
# so this local route is not registered.
if not getattr(settings, "USE_S3_STORAGE", False):
    if settings.DEBUG:
        urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    else:
        urlpatterns += [
            re_path(r"^media/(?P<path>.*)$", serve_media, {"document_root": settings.MEDIA_ROOT}),
        ]

admin.site.site_header = "Rwanda Vehicle Connect administration"
admin.site.site_title = "Rwanda Vehicle Connect"
admin.site.index_title = "Platform data management"
