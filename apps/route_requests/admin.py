from django.contrib import admin

from .models import RouteRequest, RouteRequestInterest


class RouteRequestInterestInline(admin.TabularInline):
    model = RouteRequestInterest
    extra = 0
    readonly_fields = ("provider", "message", "created_at")


@admin.register(RouteRequest)
class RouteRequestAdmin(admin.ModelAdmin):
    list_display = ("origin", "destination", "travel_date", "preferred_time", "passengers", "customer", "status")
    list_filter = ("status", "travel_date")
    search_fields = ("origin__name", "destination__name", "customer__email")
    inlines = [RouteRequestInterestInline]
