from django.urls import path

from . import views

app_name = "vehicles"

urlpatterns = [
    path("", views.VehicleListView.as_view(), name="list"),
    path("<int:pk>/", views.VehicleDetailView.as_view(), name="detail"),
    path("<int:pk>/availability/", views.availability_check, name="availability"),
    path("<int:pk>/save/", views.save_toggle, name="save_toggle"),
    path("compare/", views.compare_vehicles, name="compare"),
    path("<int:pk>/calendar/", views.availability_calendar, name="calendar"),
]
