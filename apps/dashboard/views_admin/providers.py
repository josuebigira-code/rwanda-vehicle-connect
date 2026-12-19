"""Providers views."""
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



from .common import _paginate, _parse_int


@admin_required
def admin_providers(request):
    qs = ProviderProfile.objects.select_related("user", "district").annotate(vehicle_total=Count("vehicles", distinct=True))
    status = request.GET.get("status", "")
    category = request.GET.get("category", "")
    q = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if category:
        qs = qs.filter(category=category)
    if q:
        qs = qs.filter(Q(business_name__icontains=q) | Q(user__email__icontains=q) | Q(user__full_name__icontains=q))
    page, providers = _paginate(request, qs.order_by("-created_at"))
    return render(
        request,
        "dashboard/admin/providers.html",
        {
            "dashboard_role": "admin", "page": page, "providers": providers, "params": request.GET,
            "statuses": ProviderProfile.Status.choices, "categories": ProviderProfile.Category.choices,
        },
    )



@admin_required
def admin_provider_detail(request, pk):
    provider = get_object_or_404(ProviderProfile.objects.select_related("user", "district", "reviewed_by").prefetch_related("credentials", "vehicles", "verifications__acted_by"), pk=pk)
    context = {
        "dashboard_role": "admin",
        "provider": provider,
        "credentials": provider.credentials.all().order_by("-created_at"),
        "verifications": provider.verifications.select_related("acted_by"),
        "vehicles": provider.vehicles.select_related("category").order_by("-created_at"),
        "trips": provider.trips.select_related("route").order_by("-departure_time")[:10],
        "statuses": ProviderProfile.Status.choices,
    }
    return render(request, "dashboard/admin/provider_detail.html", context)



@admin_required
@require_POST
def admin_provider_action(request, pk):
    provider = get_object_or_404(ProviderProfile.objects.select_related("user"), pk=pk)
    action = request.POST.get("action")
    try:
        if action == "start_review":
            start_review(provider, request.user, request.POST.get("notes", ""))
            messages.success(request, "Provider application moved to review.")
        elif action == "approve":
            approve_provider(provider, request.user, request.POST.get("notes", ""))
            log_audit(request.user, "provider.approved", target=provider, request=request)
            messages.success(request, "Provider verified.")
        elif action == "reject":
            reject_provider(provider, request.user, request.POST.get("reason", ""))
            log_audit(request.user, "provider.rejected", target=provider, description=request.POST.get("reason", ""), request=request)
            messages.success(request, "Provider application rejected. They were notified.")
        elif action == "suspend":
            suspend_provider(provider, request.user, request.POST.get("reason", ""))
            log_audit(request.user, "provider.suspended", target=provider, description=request.POST.get("reason", ""), request=request)
            messages.success(request, "Provider suspended.")
        elif action == "reinstate":
            reinstate_provider(provider, request.user, request.POST.get("notes", ""))
            log_audit(request.user, "provider.reinstated", target=provider, request=request)
            messages.success(request, "Provider reinstated.")
        elif action == "credential_approve":
            credential = get_object_or_404(ProviderCredential.objects.select_related("provider"), pk=_parse_int(request.POST.get("credential_id")), provider=provider)
            approve_credential(credential, request.user, request.POST.get("notes", ""))
            messages.success(request, "Document verified.")
        elif action == "credential_reject":
            credential = get_object_or_404(ProviderCredential.objects.select_related("provider"), pk=_parse_int(request.POST.get("credential_id")), provider=provider)
            reject_credential(credential, request.user, request.POST.get("notes", ""))
            messages.success(request, "Document rejected. The provider was notified.")
        else:
            messages.error(request, "Unknown action.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:admin_provider_detail", pk=provider.pk)



