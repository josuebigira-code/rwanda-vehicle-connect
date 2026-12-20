from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.HomeView.as_view(), name="home"),
    path("how-it-works/", views.HowItWorksView.as_view(), name="how_it_works"),
    path("about/", views.AboutView.as_view(), name="about"),
    path("contact/", views.ContactView.as_view(), name="contact"),
    path("help/", views.HelpCenterView.as_view(), name="help_center"),
    path("terms/", views.TermsView.as_view(), name="terms"),
    path("privacy/", views.PrivacyView.as_view(), name="privacy"),
    path("healthz/", views.health, name="health"),
    path("metrics/", views.metrics, name="metrics"),
    path("carbon-offset/", views.carbon_offset, name="carbon_offset"),
    path("routes/<slug:route_slug>/", views.seo_route, name="seo_route"),
    path("districts/<slug:district_slug>/", views.seo_district, name="seo_district"),
    path("internal/tasks/run/", views.run_scheduled_tasks_view, name="run_scheduled_tasks"),
]
