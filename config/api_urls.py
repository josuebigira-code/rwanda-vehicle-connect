"""API v1 routes (Django REST Framework).

Public read endpoints plus authenticated booking, notification and payment APIs.
This module is mounted at both ``/api/v1/`` and ``/api/`` (legacy alias).
"""
from django.urls import include, path

from apps.core.api import api_root

urlpatterns = [
    path("", api_root, name="api_root"),
    path("", include("apps.core.api_urls")),
    path("vehicles/", include("apps.vehicles.api_urls")),
    path("transport/", include("apps.shared_transport.api_urls")),
    path("rentals/", include("apps.rentals.api_urls")),
    path("notifications/", include("apps.notifications.api_urls")),
    path("payments/", include("apps.payments.api_urls")),
]
