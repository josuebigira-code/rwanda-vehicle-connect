from django.urls import path

from . import views

app_name = "rentals"

urlpatterns = [
    path("book/<int:pk>/", views.book_vehicle, name="book"),
    path("<str:reference>/", views.RentalDetailView.as_view(), name="detail"),
    path("<str:reference>/cancel/", views.cancel_rental, name="cancel"),
    path("<str:reference>/provider/<str:action>/", views.provider_action, name="provider_action"),
]
