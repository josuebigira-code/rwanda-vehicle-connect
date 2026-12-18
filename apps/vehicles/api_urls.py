from django.urls import path

from .api import vehicle_detail, vehicle_list

urlpatterns = [
    path("", vehicle_list, name="api_vehicle_list"),
    path("<int:pk>/", vehicle_detail, name="api_vehicle_detail"),
]
