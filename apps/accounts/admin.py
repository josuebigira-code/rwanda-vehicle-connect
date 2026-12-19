from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from django.utils import timezone

from .models import IdentityVerification, LoyaltyAccount, LoyaltyTransaction, User, UserProfile


class PlatformUserCreationForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("email", "full_name", "phone", "role")


class PlatformUserChangeForm(UserChangeForm):
    class Meta:
        model = User
        fields = "__all__"


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    add_form = PlatformUserCreationForm
    form = PlatformUserChangeForm
    model = User
    list_display = ("email", "full_name", "role", "phone", "is_active", "is_staff", "date_joined")
    list_filter = ("role", "is_active", "is_staff", "is_superuser")
    search_fields = ("email", "full_name", "phone")
    ordering = ("-date_joined",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("full_name", "phone")}),
        ("Role and permissions", {"fields": ("role", "is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "full_name", "phone", "role", "password1", "password2")}),
    )


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "district", "sector", "phone_verified", "email_verified")
    search_fields = ("user__email", "user__full_name", "national_id")
    raw_id_fields = ("user",)


@admin.register(IdentityVerification)
class IdentityVerificationAdmin(admin.ModelAdmin):
    list_display = ("user", "document_type", "status", "expiry_date", "reviewed_by", "reviewed_at")
    list_filter = ("status", "document_type")
    search_fields = ("user__email", "user__full_name", "document_number")
    raw_id_fields = ("user", "reviewed_by")
    readonly_fields = ("reviewed_at",)
    actions = ["approve_selected", "reject_selected"]

    def _set_status(self, request, queryset, status):
        updated = queryset.update(status=status, reviewed_by=request.user, reviewed_at=timezone.now())
        self.message_user(request, f"{updated} verification record(s) marked {status}.")

    @admin.action(description="Approve selected verifications")
    def approve_selected(self, request, queryset):
        self._set_status(request, queryset, IdentityVerification.Status.APPROVED)

    @admin.action(description="Reject selected verifications")
    def reject_selected(self, request, queryset):
        self._set_status(request, queryset, IdentityVerification.Status.REJECTED)


@admin.register(LoyaltyAccount)
class LoyaltyAccountAdmin(admin.ModelAdmin):
    list_display = ("user", "points", "lifetime_points", "tier_label", "updated_at")
    search_fields = ("user__email", "user__full_name")
    raw_id_fields = ("user",)


@admin.register(LoyaltyTransaction)
class LoyaltyTransactionAdmin(admin.ModelAdmin):
    list_display = ("account", "points", "reason", "reference", "created_at")
    search_fields = ("account__user__email", "reason", "reference")
