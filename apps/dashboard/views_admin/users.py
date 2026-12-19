"""Users views."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.conf import settings
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Role, User
from apps.core.models import AuditLog, PlatformSetting
from apps.core.services import log_audit
from apps.locations.models import Cell, District, Place, Sector, Village
from apps.payments.models import Commission, Payment, ProviderSettlement, Refund
from apps.payments.services import (
    complete_refund_manually,
    create_settlement,
    mark_settlement_paid,
    process_refund,
    request_refund,
    void_settlement,
    waive_commission,
)
from apps.providers.models import ProviderCredential, ProviderProfile
from apps.providers.services import (
    approve_credential,
    approve_provider,
    reinstate_provider,
    reject_credential,
    reject_provider,
    start_review,
    suspend_provider,
)
from apps.rentals.models import RentalBooking
from apps.shared_transport.models import PassengerBooking, TransportTrip
from apps.subscriptions.models import ProviderSubscription, SubscriptionPlan
from apps.vehicles.models import Vehicle, VehicleCategory, VehicleDocument
from apps.vehicles.services import publish_blockers
from ..decorators import admin_required
from ..forms import (
    CategoryForm,
    PlanForm,
    PlatformSettingForm,
    RefundForm,
    SupportTicketResponseForm,
)
from ..models import SupportTicket



from .common import _paginate


@admin_required
def admin_users(request):
    qs = User.objects.select_related("profile", "profile__district").annotate(
        provider_pk_count=Count("provider_profile", distinct=True)
    )
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    active = request.GET.get("active", "")
    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(full_name__icontains=q) | Q(phone__icontains=q))
    if role:
        qs = qs.filter(role=role)
    if active == "1":
        qs = qs.filter(is_active=True)
    elif active == "0":
        qs = qs.filter(is_active=False)
    page, users = _paginate(request, qs.order_by("-date_joined"))
    return render(
        request,
        "dashboard/admin/users.html",
        {"dashboard_role": "admin", "page": page, "users": users, "params": request.GET, "roles": Role.choices},
    )



@admin_required
def admin_user_detail(request, pk):
    account = get_object_or_404(User.objects.select_related("profile", "profile__district"), pk=pk)
    context = {
        "dashboard_role": "admin",
        "account": account,
        "provider": getattr(account, "provider_profile", None),
        "rental_bookings": RentalBooking.objects.filter(customer=account).select_related("vehicle")[:10],
        "passenger_bookings": PassengerBooking.objects.filter(customer=account).select_related("trip__route")[:10],
        "payments": Payment.objects.filter(payer=account)[:10],
        "notifications": account.notifications.all()[:10],
        "audit_logs": AuditLog.objects.filter(actor=account)[:15],
        "roles": Role.choices,
        "is_self": account.pk == request.user.pk,
    }
    return render(request, "dashboard/admin/user_detail.html", context)



@admin_required
@require_POST
def admin_user_action(request, pk):
    account = get_object_or_404(User, pk=pk)
    action = request.POST.get("action")
    if action == "toggle_active":
        if account.pk == request.user.pk:
            messages.error(request, "You cannot deactivate your own account.")
        else:
            account.is_active = not account.is_active
            account.save(update_fields=["is_active"])
            state = "activated" if account.is_active else "deactivated"
            log_audit(request.user, f"user.{state}", target=account, request=request)
            messages.success(request, f"Account {state}.")
    elif action == "change_role":
        new_role = request.POST.get("role", "")
        if new_role not in Role.values:
            messages.error(request, "Unknown role.")
        elif account.pk == request.user.pk and new_role != Role.ADMIN:
            messages.error(request, "You cannot remove your own administrator role.")
        else:
            old_role = account.role
            account.role = new_role
            if new_role == Role.ADMIN:
                account.is_staff = True
            account.save(update_fields=["role", "is_staff"])
            log_audit(request.user, "user.role_changed", target=account, description=f"{old_role} -> {new_role}", request=request)
            messages.success(request, f"Role changed to {account.get_role_display()}.")
    else:
        messages.error(request, "Unknown action.")
    return redirect("dashboard:admin_user_detail", pk=account.pk)



