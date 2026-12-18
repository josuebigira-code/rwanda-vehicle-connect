from django.urls import path

from . import views

app_name = "route_requests"

urlpatterns = [
    path("", views.ProviderDemandView.as_view(), name="demand"),
    path("new/", views.create_request, name="create"),
    path("<int:pk>/", views.RouteRequestDetailView.as_view(), name="detail"),
    path("<int:pk>/interest/", views.express_interest_view, name="interest"),
    path("<int:pk>/close/", views.close_request, name="close"),
]
