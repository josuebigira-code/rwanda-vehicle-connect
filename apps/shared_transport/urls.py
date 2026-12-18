from django.urls import path

from . import views

app_name = "shared_transport"

urlpatterns = [
    path("search/", views.TransportSearchView.as_view(), name="search"),
    path("trips/", views.TripListView.as_view(), name="trips"),
    path("trips/<int:pk>/", views.TripDetailView.as_view(), name="trip_detail"),
    path("trips/<int:pk>/hold/", views.trip_hold, name="trip_hold"),
    path("bookings/<str:reference>/", views.BookingDetailView.as_view(), name="booking_detail"),
    path("bookings/<str:reference>/cancel/", views.booking_cancel, name="booking_cancel"),
    path("manage/trips/<int:pk>/manifest/", views.provider_manifest, name="provider_manifest"),
    path("manage/trips/<int:pk>/status/", views.provider_trip_status, name="provider_trip_status"),
    path("manage/tickets/<int:pk>/check-in/", views.provider_ticket_check_in, name="provider_ticket_check_in"),
]
