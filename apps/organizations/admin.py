from django.contrib import admin

from .models import Organization, OrganizationMember, Quotation, VehicleRequest


class OrganizationMemberInline(admin.TabularInline):
    model = OrganizationMember
    extra = 0


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "org_type", "district", "status", "created_at")
    list_filter = ("org_type", "status")
    search_fields = ("name", "registration_number")
    inlines = [OrganizationMemberInline]


@admin.register(VehicleRequest)
class VehicleRequestAdmin(admin.ModelAdmin):
    list_display = ("organization", "purpose", "quantity", "start_date", "end_date", "status")
    list_filter = ("status",)


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = ("vehicle_request", "provider", "amount", "status", "valid_until")
    list_filter = ("status",)
