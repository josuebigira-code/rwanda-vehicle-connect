from django.urls import path

from .api import unread_notifications

urlpatterns = [
    path("unread/", unread_notifications, name="api_notifications_unread"),
]
