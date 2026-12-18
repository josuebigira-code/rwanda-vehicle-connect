from django.urls import path

from .api import trip_list, trip_seats

urlpatterns = [
    path("trips/", trip_list, name="api_trip_list"),
    path("trips/<int:pk>/seats/", trip_seats, name="api_trip_seats"),
]
