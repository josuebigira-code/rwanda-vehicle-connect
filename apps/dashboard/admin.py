from django.contrib import admin

from .models import SupportTicket


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("subject", "name", "email", "category", "status", "created_at")
    list_filter = ("status", "category")
    search_fields = ("subject", "name", "email", "message")
