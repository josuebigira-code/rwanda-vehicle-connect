from django.urls import path

from . import views

app_name = "providers"

urlpatterns = [
    path("", views.ProviderDirectoryView.as_view(), name="directory"),
    path("<slug:slug>/", views.ProviderDetailView.as_view(), name="detail"),
    path("<slug:slug>/reviews/", views.provider_public_reviews, name="reviews"),
]
