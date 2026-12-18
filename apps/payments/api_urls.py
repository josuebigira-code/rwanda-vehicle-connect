from django.urls import path

from .api import my_payments

urlpatterns = [
    path("mine/", my_payments, name="api_my_payments"),
]
