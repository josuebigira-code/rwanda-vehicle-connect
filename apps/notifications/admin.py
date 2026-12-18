from django.contrib import admin

from .models import Notification, NotificationPreference


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("user", "kind", "title", "is_read", "email_sent", "created_at")
    list_filter = ("kind", "is_read", "email_sent")
    search_fields = ("user__email", "title", "body")
    raw_id_fields = ("user",)


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "in_app", "email", "sms", "booking_updates", "trip_updates")
    raw_id_fields = ("user",)
