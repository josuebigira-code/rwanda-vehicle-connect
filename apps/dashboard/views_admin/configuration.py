"""Configuration views."""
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
def admin_settings(request):
    settings_qs = PlatformSetting.objects.all().order_by("key")
    return render(request, "dashboard/admin/settings.html", {"dashboard_role": "admin", "settings": settings_qs})



@admin_required
def admin_setting_edit(request, pk):
    setting = get_object_or_404(PlatformSetting, pk=pk)
    form = PlatformSettingForm(request.POST or None, instance=setting)
    if request.method == "POST" and form.is_valid():
        old_value = setting.value
        form.save()
        log_audit(request.user, "setting.updated", target=setting, description=f"{setting.key}: {old_value} -> {setting.value}", request=request)
        messages.success(request, f"Setting '{setting.key}' updated.")
        return redirect("dashboard:admin_settings")
    return render(
        request, "dashboard/admin/setting_edit.html",
        {"dashboard_role": "admin", "form": form, "setting": setting},
    )



@admin_required
def admin_plans(request):
    return render(request, "dashboard/admin/plans.html", {"dashboard_role": "admin", "plans": SubscriptionPlan.objects.order_by("sort_order", "price")})



@admin_required
def admin_plan_edit(request, pk=None):
    plan = get_object_or_404(SubscriptionPlan, pk=pk) if pk else None
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        plan = form.save()
        log_audit(request.user, "plan.saved", target=plan, description=plan.name, request=request)
        messages.success(request, "Subscription plan saved.")
        return redirect("dashboard:admin_plans")
    return render(request, "dashboard/admin/plan_edit.html", {"dashboard_role": "admin", "form": form, "plan": plan})



@admin_required
def admin_categories(request):
    return render(request, "dashboard/admin/categories.html", {"dashboard_role": "admin", "categories": VehicleCategory.objects.order_by("sort_order", "name")})



@admin_required
def admin_category_edit(request, pk=None):
    category = get_object_or_404(VehicleCategory, pk=pk) if pk else None
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        category = form.save()
        log_audit(request.user, "category.saved", target=category, description=category.name, request=request)
        messages.success(request, "Vehicle category saved.")
        return redirect("dashboard:admin_categories")
    return render(request, "dashboard/admin/category_edit.html", {"dashboard_role": "admin", "form": form, "category": category})



@admin_required
def admin_locations(request):
    context = {
        "dashboard_role": "admin",
        "district_count": District.objects.count(),
        "sector_count": Sector.objects.count(),
        "cell_count": Cell.objects.count(),
        "village_count": Village.objects.count(),
        "place_count": Place.objects.count(),
        "districts": District.objects.annotate(sector_total=Count("sectors")).order_by("province", "name"),
    }
    return render(request, "dashboard/admin/locations.html", context)



@admin_required
def admin_support(request):
    qs = SupportTicket.objects.select_related("user", "resolved_by")
    status = request.GET.get("status", "")
    if status:
        qs = qs.filter(status=status)
    page, tickets = _paginate(request, qs.order_by("-created_at"))
    return render(
        request, "dashboard/admin/support.html",
        {"dashboard_role": "admin", "page": page, "tickets": tickets, "params": request.GET, "statuses": SupportTicket.Status.choices},
    )



@admin_required
def admin_support_detail(request, pk):
    ticket = get_object_or_404(SupportTicket.objects.select_related("user"), pk=pk)
    form = SupportTicketResponseForm(request.POST or None, instance=ticket)
    if request.method == "POST" and form.is_valid():
        ticket = form.save(commit=False)
        ticket.resolved_by = request.user
        if ticket.status in (SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED):
            ticket.resolved_at = timezone.now()
        ticket.save()
        log_audit(request.user, "support.responded", target=ticket, description=ticket.status, request=request)
        if ticket.admin_response.strip():
            if ticket.user:
                from apps.notifications.services import notify

                notify(
                    ticket.user,
                    kind="system",
                    title=f"Support reply: {ticket.subject}",
                    body=ticket.admin_response,
                    url=reverse("core:contact"),
                )
            else:
                try:
                    send_mail(
                        subject=f"[Rwanda Vehicle Connect] Re: {ticket.subject}",
                        message=ticket.admin_response,
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        recipient_list=[ticket.email],
                        fail_silently=True,
                    )
                except Exception:  # pragma: no cover
                    pass
        messages.success(request, "Ticket updated. The customer received your reply.")
        return redirect("dashboard:admin_support_detail", pk=ticket.pk)
    return render(request, "dashboard/admin/support_detail.html", {"dashboard_role": "admin", "ticket": ticket, "form": form})



@admin_required
def admin_audit(request):
    qs = AuditLog.objects.select_related("actor")
    action = request.GET.get("action", "")
    q = request.GET.get("q", "").strip()
    if action:
        qs = qs.filter(action__startswith=action)
    if q:
        qs = qs.filter(Q(description__icontains=q) | Q(actor__email__icontains=q) | Q(target_id__icontains=q))
    page, logs = _paginate(request, qs.order_by("-created_at"), per_page=50)
    actions = sorted(set(AuditLog.objects.values_list("action", flat=True)))
    return render(
        request, "dashboard/admin/audit.html",
        {"dashboard_role": "admin", "page": page, "logs": logs, "params": request.GET, "actions": actions},
    )



