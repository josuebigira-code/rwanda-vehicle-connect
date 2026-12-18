from django.contrib import admin

from .models import ProviderSubscription, SubscriptionPlan


@admin.register(SubscriptionPlan)
class SubscriptionPlanAdmin(admin.ModelAdmin):
    list_display = ("name", "price", "billing_period", "duration_days", "max_vehicles", "max_trips_per_month", "is_active", "sort_order")
    list_filter = ("is_active", "billing_period")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(ProviderSubscription)
class ProviderSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("provider", "plan", "status", "start_date", "end_date", "amount_paid")
    list_filter = ("status", "plan")
    search_fields = ("provider__business_name", "provider__user__email")
    raw_id_fields = ("provider", "payment")
