from django.urls import path

from . import views

app_name = "locations"

urlpatterns = [
    path("districts/<int:district_id>/sectors/", views.sectors_by_district, name="sectors_by_district"),
]
