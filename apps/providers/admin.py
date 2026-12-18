from django.contrib import admin

from .models import Driver, ProviderCredential, ProviderProfile, ProviderVerification


class ProviderCredentialInline(admin.TabularInline):
    model = ProviderCredential
    extra = 0
    readonly_fields = ("status", "verified_by", "verified_at")


class ProviderVerificationInline(admin.TabularInline):
    model = ProviderVerification
    extra = 0
    readonly_fields = ("from_status", "to_status", "acted_by", "notes", "created_at")
    can_delete = False


@admin.register(ProviderProfile)
class ProviderProfileAdmin(admin.ModelAdmin):
    list_display = ("display_name", "category", "district", "status", "rating_average", "created_at")
    list_filter = ("status", "category", "district")
    search_fields = ("business_name", "user__email", "user__full_name", "phone")
    readonly_fields = ("slug", "verified_at", "submitted_at", "rating_average", "rating_count")
    inlines = [ProviderCredentialInline, ProviderVerificationInline]


@admin.register(ProviderCredential)
class ProviderCredentialAdmin(admin.ModelAdmin):
    list_display = ("title", "provider", "credential_type", "status", "expiry_date")
    list_filter = ("status", "credential_type")
    search_fields = ("title", "provider__business_name", "document_number")


@admin.register(Driver)
class DriverAdmin(admin.ModelAdmin):
    list_display = ("full_name", "provider", "licence_number", "licence_expiry", "status")
    list_filter = ("status",)
    search_fields = ("full_name", "licence_number", "phone")
