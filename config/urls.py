from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path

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
    path("api/", include("config.api_urls")),
]

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"

from django.views.static import serve as serve_media

# Serve user-uploaded media. In debug Django's static() helper is used; in
# production we fall back to the static file view so images keep working on
# hosts without a separate media server. For durable storage configure an
# external backend (S3/R2/Cloudinary) - see settings.
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    urlpatterns += [
        re_path(r"^media/(?P<path>.*)$", serve_media, {"document_root": settings.MEDIA_ROOT}),
    ]

admin.site.site_header = "Rwanda Vehicle Connect administration"
admin.site.site_title = "Rwanda Vehicle Connect"
admin.site.index_title = "Platform data management"
