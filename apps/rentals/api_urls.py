from django.urls import path

from .api import my_rentals

urlpatterns = [
    path("mine/", my_rentals, name="api_my_rentals"),
]
