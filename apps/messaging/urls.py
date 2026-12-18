from django.urls import path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.InboxView.as_view(), name="inbox"),
    path("start/", views.start_conversation, name="start"),
    path("<int:pk>/", views.ConversationDetailView.as_view(), name="conversation"),
]
