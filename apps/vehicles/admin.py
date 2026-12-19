from django.contrib import admin

from .models import SavedVehicle, Vehicle, VehicleAvailability, VehicleCategory, VehicleDocument, VehicleImage, VehicleInsurance, VehicleMaintenance, VehiclePrice


class VehicleImageInline(admin.TabularInline):
    model = VehicleImage
    extra = 0


class VehicleDocumentInline(admin.TabularInline):
    model = VehicleDocument
    extra = 0


class VehiclePriceInline(admin.TabularInline):
    model = VehiclePrice
    extra = 0


@admin.register(VehicleCategory)
class VehicleCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "icon", "sort_order", "is_active")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("__str__", "provider", "category", "district", "daily_price", "status", "is_verified", "is_featured")
    list_filter = ("status", "category", "district", "arrangement", "is_verified", "is_featured")
    search_fields = ("make", "model", "registration_number", "provider__business_name")
    readonly_fields = ("approved_at", "approved_by", "rating_average", "rating_count", "total_trips")
    inlines = [VehicleImageInline, VehicleDocumentInline, VehiclePriceInline]


@admin.register(VehicleAvailability)
class VehicleAvailabilityAdmin(admin.ModelAdmin):
    list_display = ("vehicle", "start_date", "end_date", "reason")
    search_fields = ("vehicle__make", "vehicle__model", "vehicle__registration_number")


@admin.register(SavedVehicle)
class SavedVehicleAdmin(admin.ModelAdmin):
    list_display = ("user", "vehicle", "created_at")


@admin.register(VehicleInsurance)
class VehicleInsuranceAdmin(admin.ModelAdmin):
    list_display = ("vehicle", "insurer", "policy_number", "cover_type", "start_date", "expiry_date", "premium")
    list_filter = ("cover_type",)
    search_fields = ("vehicle__make", "vehicle__model", "vehicle__registration_number", "insurer", "policy_number")


@admin.register(VehicleMaintenance)
class VehicleMaintenanceAdmin(admin.ModelAdmin):
    list_display = ("vehicle", "service_type", "scheduled_date", "completed_date", "cost", "status", "blocks_availability")
    list_filter = ("status", "blocks_availability")
    search_fields = ("vehicle__make", "vehicle__model", "vehicle__registration_number", "service_type")
