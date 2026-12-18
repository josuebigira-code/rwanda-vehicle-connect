from django.urls import path

from .api import platform_info

urlpatterns = [
    path("info/", platform_info, name="api_platform_info"),
]
