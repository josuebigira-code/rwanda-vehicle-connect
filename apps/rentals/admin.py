from django.contrib import admin

from .models import RentalAgreement, RentalBooking, RentalBookingStatusHistory, RentalCancellation, RentalExtension, RentalIncident, RentalPricingSnapshot


class RentalBookingStatusHistoryInline(admin.TabularInline):
    model = RentalBookingStatusHistory
    extra = 0
    readonly_fields = ("from_status", "to_status", "changed_by", "note", "created_at")
    can_delete = False


@admin.register(RentalBooking)
class RentalBookingAdmin(admin.ModelAdmin):
    list_display = ("reference", "vehicle", "customer", "provider", "start_date", "end_date", "total_amount", "status")
    list_filter = ("status", "arrangement")
    search_fields = ("reference", "customer__email", "vehicle__registration_number", "provider__business_name")
    readonly_fields = ("reference", "confirmed_at", "cancelled_at", "completed_at", "created_at", "updated_at")
    inlines = [RentalBookingStatusHistoryInline]


@admin.register(RentalPricingSnapshot)
class RentalPricingSnapshotAdmin(admin.ModelAdmin):
    list_display = ("booking", "days", "daily_rate", "total_amount", "commission_rate", "commission_amount")
    search_fields = ("booking__reference",)


@admin.register(RentalCancellation)
class RentalCancellationAdmin(admin.ModelAdmin):
    list_display = ("booking", "cancelled_by_role", "reason", "days_before_start", "refund_amount", "created_at")
    list_filter = ("cancelled_by_role", "reason")
    search_fields = ("booking__reference",)


@admin.register(RentalIncident)
class RentalIncidentAdmin(admin.ModelAdmin):
    list_display = ("booking", "title", "status", "reported_by")
    list_filter = ("status",)
    search_fields = ("booking__reference", "title")


@admin.register(RentalExtension)
class RentalExtensionAdmin(admin.ModelAdmin):
    list_display = ("booking", "new_end_date", "status", "additional_amount")
    list_filter = ("status",)
    search_fields = ("booking__reference",)


@admin.register(RentalAgreement)
class RentalAgreementAdmin(admin.ModelAdmin):
    list_display = ("booking", "customer_acknowledged", "provider_acknowledged")
    search_fields = ("booking__reference",)
