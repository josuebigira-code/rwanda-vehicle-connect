from django.contrib import admin

from .models import Commission, Dispute, Payment, PaymentTransaction, ProviderSettlement, Refund


class PaymentTransactionInline(admin.TabularInline):
    model = PaymentTransaction
    extra = 0
    readonly_fields = ("kind", "reference", "idempotency_key", "signature_valid", "note", "created_at")
    can_delete = False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "purpose", "amount", "currency", "method", "gateway", "status", "payer", "created_at")
    list_filter = ("status", "purpose", "method", "gateway")
    search_fields = ("reference", "gateway_reference", "payer__email", "provider__business_name")
    readonly_fields = ("reference", "paid_at", "created_at", "updated_at", "gateway_reference")
    inlines = [PaymentTransactionInline]


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ("payment", "amount", "status", "reason", "created_at", "processed_at")
    list_filter = ("status",)
    search_fields = ("payment__reference", "reason")


@admin.register(Commission)
class CommissionAdmin(admin.ModelAdmin):
    list_display = ("booking_reference", "provider", "booking_amount", "rate_percent", "amount", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("booking_reference", "provider__business_name")


@admin.register(ProviderSettlement)
class ProviderSettlementAdmin(admin.ModelAdmin):
    list_display = ("reference", "provider", "total_commission", "amount_received", "status", "period_start", "period_end")
    list_filter = ("status",)
    search_fields = ("reference", "provider__business_name")


@admin.register(Dispute)
class DisputeAdmin(admin.ModelAdmin):
    list_display = ("reference", "status", "raised_by", "against_provider", "created_at", "resolved_at")
    list_filter = ("status",)
    search_fields = ("reference", "reason", "raised_by__email", "against_provider__business_name")
