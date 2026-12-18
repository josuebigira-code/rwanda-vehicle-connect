from django.apps import AppConfig


class SharedTransportConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.shared_transport"
    label = "shared_transport"
    verbose_name = "Shared transport"
