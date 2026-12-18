"""API v1 routes (Django REST Framework).

Public read endpoints plus authenticated booking, notification and payment APIs.
"""
from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.api_urls")),
    path("vehicles/", include("apps.vehicles.api_urls")),
    path("transport/", include("apps.shared_transport.api_urls")),
    path("rentals/", include("apps.rentals.api_urls")),
    path("notifications/", include("apps.notifications.api_urls")),
    path("payments/", include("apps.payments.api_urls")),
]
