"""Finance views."""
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
def admin_payments(request):
    qs = Payment.objects.select_related("payer", "provider", "rental_booking", "passenger_booking")
    status = request.GET.get("status", "")
    purpose = request.GET.get("purpose", "")
    q = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if purpose:
        qs = qs.filter(purpose=purpose)
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(gateway_reference__icontains=q) | Q(payer__email__icontains=q))
    page, payments = _paginate(request, qs.order_by("-created_at"))
    totals = {
        "successful": Payment.objects.filter(status__in=[Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED]).aggregate(t=Sum("amount"))["t"] or 0,
        "failed": Payment.objects.filter(status=Payment.Status.FAILED).count(),
        "pending": Payment.objects.filter(status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING]).count(),
    }
    return render(
        request, "dashboard/admin/payments.html",
        {
            "dashboard_role": "admin", "page": page, "payments": payments, "params": request.GET,
            "statuses": Payment.Status.choices, "purposes": Payment.Purpose.choices, "totals": totals,
        },
    )



@admin_required
def admin_payment_detail(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("payer", "provider", "rental_booking", "passenger_booking"), pk=pk)
    return render(
        request,
        "dashboard/admin/payment_detail.html",
        {
            "dashboard_role": "admin",
            "payment": payment,
            "transactions": payment.transactions.all(),
            "refunds": payment.refunds.select_related("requested_by", "processed_by"),
            "refund_form": RefundForm(),
        },
    )



@admin_required
@require_POST
def admin_payment_refund(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    form = RefundForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Enter a valid refund amount and reason.")
        return redirect("dashboard:admin_payment_detail", pk=payment.pk)
    try:
        refund = request_refund(payment, form.cleaned_data["amount"], form.cleaned_data["reason"], requested_by=request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("dashboard:admin_payment_detail", pk=payment.pk)
    refund = process_refund(refund, actor=request.user)
    if refund.status == Refund.Status.COMPLETED:
        messages.success(request, f"Refund of RWF {refund.amount:,.0f} completed.")
    elif refund.status == Refund.Status.FAILED:
        messages.warning(
            request,
            f"Refund RWF {refund.amount:,.0f} recorded but not completed by the gateway: {refund.notes} "
            "Process it manually, then mark it as completed on the Refunds page.",
        )
    else:
        messages.info(request, "Refund recorded as pending.")
    return redirect("dashboard:admin_payment_detail", pk=payment.pk)



@admin_required
def admin_refunds(request):
    qs = Refund.objects.select_related("payment", "requested_by", "processed_by")
    status = request.GET.get("status", "")
    if status:
        qs = qs.filter(status=status)
    page, refunds = _paginate(request, qs.order_by("-created_at"))
    return render(
        request, "dashboard/admin/refunds.html",
        {"dashboard_role": "admin", "page": page, "refunds": refunds, "params": request.GET, "statuses": Refund.Status.choices},
    )



@admin_required
@require_POST
def admin_refund_action(request, pk):
    refund = get_object_or_404(Refund.objects.select_related("payment"), pk=pk)
    action = request.POST.get("action")
    if action == "process":
        result = process_refund(refund, actor=request.user)
        if result.status == Refund.Status.COMPLETED:
            messages.success(request, "Refund completed.")
        else:
            messages.warning(request, f"Refund not completed: {result.notes}")
    elif action == "complete_manual":
        complete_refund_manually(refund, request.user, note=request.POST.get("note", "Processed manually outside the platform."))
        log_audit(request.user, "refund.completed_manually", target=refund.payment, request=request)
        messages.success(request, "Refund marked as completed manually.")
    else:
        messages.error(request, "Unknown action.")
    return redirect("dashboard:admin_refunds")



@admin_required
def admin_commissions(request):
    qs = Commission.objects.select_related("provider", "rental_booking", "passenger_booking", "settlement")
    status = request.GET.get("status", "")
    provider_id = _parse_int(request.GET.get("provider"))
    if status:
        qs = qs.filter(status=status)
    if provider_id:
        qs = qs.filter(provider_id=provider_id)
    page, commissions = _paginate(request, qs.order_by("-created_at"), per_page=30)
    providers = ProviderProfile.objects.filter(commissions__isnull=False).distinct().order_by("business_name", "user__full_name")
    totals = {value: Commission.objects.filter(status=value).aggregate(t=Sum("amount"))["t"] or 0 for value, _ in Commission.Status.choices}
    payable_providers = []
    for provider in providers:
        owed = provider.commissions.filter(status=Commission.Status.ACCRUED).exclude(settlement__status=ProviderSettlement.Status.PENDING).aggregate(t=Sum("amount"))["t"] or 0
        payable_providers.append({"provider": provider, "owed": owed})
    return render(
        request, "dashboard/admin/commissions.html",
        {
            "dashboard_role": "admin", "page": page, "commissions": commissions, "params": request.GET,
            "statuses": Commission.Status.choices, "totals": totals, "providers": providers, "payable_providers": payable_providers,
        },
    )



@admin_required
@require_POST
def admin_commission_action(request, pk):
    commission = get_object_or_404(Commission, pk=pk)
    action = request.POST.get("action")
    if action == "waive":
        try:
            waive_commission(commission, request.user, request.POST.get("reason", "") or "Waived by administrator.")
            messages.success(request, "Commission waived.")
        except ValueError as exc:
            messages.error(request, str(exc))
    else:
        messages.error(request, "Unknown action.")
    return redirect("dashboard:admin_commissions")



@admin_required
@require_POST
def admin_settlement_create(request):
    provider = get_object_or_404(ProviderProfile, pk=_parse_int(request.POST.get("provider_id")))
    commissions = provider.commissions.filter(status=Commission.Status.ACCRUED).exclude(settlement__status=ProviderSettlement.Status.PENDING)
    try:
        settlement = create_settlement(provider, commissions, request.user, notes=request.POST.get("notes", ""))
        messages.success(
            request,
            f"Settlement {settlement.reference} created for {provider.display_name}: RWF {settlement.total_commission:,.0f} pending payment.",
        )
        return redirect("dashboard:admin_settlements")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:admin_commissions")



@admin_required
def admin_settlements(request):
    qs = ProviderSettlement.objects.select_related("provider", "recorded_by").annotate(commission_count=Count("commissions"))
    status = request.GET.get("status", "")
    if status:
        qs = qs.filter(status=status)
    page, settlements = _paginate(request, qs.order_by("-created_at"))
    return render(
        request, "dashboard/admin/settlements.html",
        {"dashboard_role": "admin", "page": page, "settlements": settlements, "params": request.GET, "statuses": ProviderSettlement.Status.choices},
    )



@admin_required
def admin_settlement_detail(request, pk):
    settlement = get_object_or_404(ProviderSettlement.objects.select_related("provider").prefetch_related("commissions"), pk=pk)
    return render(
        request, "dashboard/admin/settlement_detail.html",
        {"dashboard_role": "admin", "settlement": settlement, "commissions": settlement.commissions.all()},
    )



@admin_required
@require_POST
def admin_settlement_action(request, pk):
    settlement = get_object_or_404(ProviderSettlement, pk=pk)
    action = request.POST.get("action")
    try:
        if action == "mark_paid":
            amount = request.POST.get("amount_received") or None
            mark_settlement_paid(
                settlement, request.user, amount_received=amount, method=request.POST.get("method", ""), notes=request.POST.get("notes", "")
            )
            messages.success(request, "Settlement marked as paid. Commissions are now settled.")
        elif action == "void":
            void_settlement(settlement, request.user, request.POST.get("reason", ""))
            messages.success(request, "Settlement voided. Commissions are owed again.")
        else:
            messages.error(request, "Unknown action.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:admin_settlement_detail", pk=settlement.pk)



@admin_required
def admin_reconciliation(request):
    """Financial reconciliation: compare money collected, refunded, owed and settled."""
    successful = [Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED]
    totals = {
        "payments_in": Payment.objects.filter(status__in=successful).aggregate(t=Sum("amount"))["t"] or 0,
        "refunds_out": Refund.objects.filter(status=Refund.Status.COMPLETED).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_accrued": Commission.objects.filter(status=Commission.Status.ACCRUED).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_settled": Commission.objects.filter(status=Commission.Status.SETTLED).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_waived": Commission.objects.filter(status=Commission.Status.WAIVED).aggregate(t=Sum("amount"))["t"] or 0,
        "settlement_pending": ProviderSettlement.objects.filter(status=ProviderSettlement.Status.PENDING).aggregate(t=Sum("total_commission"))["t"] or 0,
        "settlement_paid": ProviderSettlement.objects.filter(status=ProviderSettlement.Status.PAID).aggregate(t=Sum("amount_received"))["t"] or 0,
    }
    totals["net_after_refunds"] = (totals["payments_in"] or 0) - (totals["refunds_out"] or 0)

    rows = []
    for provider in ProviderProfile.objects.order_by("business_name", "user__full_name"):
        rows.append(
            {
                "provider": provider,
                "payments": Payment.objects.filter(provider=provider, status__in=successful).aggregate(t=Sum("amount"))["t"] or 0,
                "refunds": Refund.objects.filter(payment__provider=provider, status=Refund.Status.COMPLETED).aggregate(t=Sum("amount"))["t"] or 0,
                "accrued": provider.commissions.filter(status=Commission.Status.ACCRUED).aggregate(t=Sum("amount"))["t"] or 0,
                "settled": provider.commissions.filter(status=Commission.Status.SETTLED).aggregate(t=Sum("amount"))["t"] or 0,
                "pending_settlement": provider.settlements.filter(status=ProviderSettlement.Status.PENDING).aggregate(t=Sum("total_commission"))["t"] or 0,
                "paid_settlement": provider.settlements.filter(status=ProviderSettlement.Status.PAID).aggregate(t=Sum("amount_received"))["t"] or 0,
            }
        )
    return render(
        request,
        "dashboard/admin/reconciliation.html",
        {"dashboard_role": "admin", "totals": totals, "rows": rows},
    )



