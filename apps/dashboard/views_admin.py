"""Custom administrator dashboard views."""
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
from .decorators import admin_required
from .forms import (
    CategoryForm,
    PlanForm,
    PlatformSettingForm,
    RefundForm,
    SupportTicketResponseForm,
)
from .models import SupportTicket


def _paginate(request, queryset, per_page=25):
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    return page, page.object_list


def _parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Analytics overview
# --------------------------------------------------------------------------- #
@admin_required
def admin_home(request):
    from datetime import date

    now = timezone.now()
    today = timezone.localdate()
    payment_ok = [Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED]
    rental_revenue_statuses = [RentalBooking.Status.CONFIRMED, RentalBooking.Status.IN_PROGRESS, RentalBooking.Status.COMPLETED]

    # Monthly gross booking value, last 6 months (real bookings only).
    months = []
    year, month = today.year, today.month
    for _ in range(6):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    months.reverse()
    tz = timezone.get_current_timezone()
    labels, rentals_series, trips_series = [], [], []
    for start in months:
        start_dt = timezone.make_aware(timezone.datetime(start.year, start.month, 1), tz)
        next_month = (start.month % 12) + 1
        next_year = start.year + (1 if start.month == 12 else 0)
        end_dt = timezone.make_aware(timezone.datetime(next_year, next_month, 1), tz)
        rentals_series.append(
            float(RentalBooking.objects.filter(status__in=rental_revenue_statuses, created_at__gte=start_dt, created_at__lt=end_dt).aggregate(t=Sum("total_amount"))["t"] or 0)
        )
        trips_series.append(
            float(PassengerBooking.objects.filter(status__in=[PassengerBooking.Status.CONFIRMED, PassengerBooking.Status.COMPLETED], created_at__gte=start_dt, created_at__lt=end_dt).aggregate(t=Sum("total_fare"))["t"] or 0)
        )
        labels.append(start.strftime("%b %Y"))

    commission_by_status = {
        value: Commission.objects.filter(status=value).aggregate(t=Sum("amount"))["t"] or 0
        for value, _ in Commission.Status.choices
    }
    payment_status_counts = {
        row["status"]: row["c"]
        for row in Payment.objects.values("status").annotate(c=Count("id"))
    }
    provider_status_counts = {
        row["status"]: row["c"]
        for row in ProviderProfile.objects.values("status").annotate(c=Count("id"))
    }
    chart_data = {
        "labels": labels,
        "rentals": rentals_series,
        "trips": trips_series,
        "payment_status": {
            "labels": [label for _, label in Payment.Status.choices],
            "values": [payment_status_counts.get(value, 0) for value, _ in Payment.Status.choices],
        },
        "provider_status": {
            "labels": [label for _, label in ProviderProfile.Status.choices],
            "values": [provider_status_counts.get(value, 0) for value, _ in ProviderProfile.Status.choices],
        },
    }
    context = {
        "dashboard_role": "admin",
        "user_count": User.objects.count(),
        "provider_count": ProviderProfile.objects.count(),
        "pending_providers": ProviderProfile.objects.filter(status__in=["pending", "under_review"]).count(),
        "verified_providers": ProviderProfile.objects.filter(status="verified").count(),
        "vehicle_count": Vehicle.objects.count(),
        "pending_vehicles": Vehicle.objects.filter(status="pending").count(),
        "rental_count": RentalBooking.objects.count(),
        "trip_count": TransportTrip.objects.count(),
        "passenger_booking_count": PassengerBooking.objects.count(),
        "payment_volume": Payment.objects.filter(status__in=payment_ok).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_accrued": commission_by_status.get(Commission.Status.ACCRUED, 0),
        "commission_settled": commission_by_status.get(Commission.Status.SETTLED, 0),
        "open_tickets": SupportTicket.objects.filter(status__in=["open", "in_progress"]).count(),
        "pending_review": {
            "providers": ProviderProfile.objects.filter(status__in=["pending", "under_review"]).select_related("user", "district")[:5],
            "vehicles": Vehicle.objects.filter(status="pending").select_related("provider", "category")[:5],
            "tickets": SupportTicket.objects.filter(status="open")[:5],
        },
        "recent_audit": AuditLog.objects.select_related("actor")[:8],
        "recent_payments": Payment.objects.select_related("payer", "provider")[:6],
        "chart_data": chart_data,
    }
    return render(request, "dashboard/admin/home.html", context)


# --------------------------------------------------------------------------- #
# Users
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Providers
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Vehicles
# --------------------------------------------------------------------------- #
@admin_required
def admin_vehicles(request):
    qs = Vehicle.objects.select_related("provider", "category", "district").prefetch_related("images", "documents")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(make__icontains=q) | Q(model__icontains=q) | Q(registration_number__icontains=q) | Q(provider__business_name__icontains=q))
    page, vehicles = _paginate(request, qs.order_by("-created_at"), per_page=15)
    return render(
        request,
        "dashboard/admin/vehicles.html",
        {"dashboard_role": "admin", "page": page, "vehicles": vehicles, "params": request.GET, "statuses": Vehicle.Status.choices},
    )


@admin_required
@require_POST
def admin_vehicle_action(request, pk):
    vehicle = get_object_or_404(Vehicle.objects.select_related("provider__user", "category"), pk=pk)
    action = request.POST.get("action")
    reason = request.POST.get("reason", "").strip()
    from apps.notifications.services import notify

    if action == "approve":
        if not vehicle.provider.is_verified:
            messages.error(request, "Approve the provider first. Unverified providers cannot publish services.")
        else:
            blockers = publish_blockers(vehicle)
            if blockers:
                messages.error(request, "Cannot approve yet: " + " ".join(blockers))
            else:
                vehicle.status = Vehicle.Status.ACTIVE
                vehicle.is_verified = True
                vehicle.approved_at = timezone.now()
                vehicle.approved_by = request.user
                vehicle.rejection_reason = ""
                vehicle.save()
                log_audit(request.user, "vehicle.approved", target=vehicle, request=request)
                notify(
                    vehicle.provider.user,
                    kind="provider_verification",
                    title=f"Vehicle approved: {vehicle.title}",
                    body="Your vehicle is now live and visible to customers.",
                    url=reverse("dashboard:provider_vehicles"),
                )
                messages.success(request, f"{vehicle.title} approved and published.")
    elif action == "reject":
        if not reason:
            messages.error(request, "Give the provider a reason for the rejection.")
        else:
            vehicle.status = Vehicle.Status.REJECTED
            vehicle.is_verified = False
            vehicle.rejection_reason = reason
            vehicle.save()
            log_audit(request.user, "vehicle.rejected", target=vehicle, description=reason, request=request)
            notify(
                vehicle.provider.user,
                kind="provider_verification",
                title=f"Vehicle needs changes: {vehicle.title}",
                body=f"Reason: {reason}. Update the listing and it will be reviewed again.",
                url=reverse("dashboard:provider_vehicle_edit", args=[vehicle.pk]),
            )
            messages.success(request, "Vehicle rejected. The provider was notified.")
    elif action == "suspend":
        if not reason:
            messages.error(request, "Give a reason for suspending the listing.")
        else:
            vehicle.status = Vehicle.Status.SUSPENDED
            vehicle.is_verified = False
            vehicle.rejection_reason = reason
            vehicle.save()
            log_audit(request.user, "vehicle.suspended", target=vehicle, description=reason, request=request)
            notify(
                vehicle.provider.user,
                kind="provider_verification",
                title=f"Listing suspended: {vehicle.title}",
                body=f"Reason: {reason}. Contact support for a review.",
                url=reverse("dashboard:provider_vehicles"),
            )
            messages.success(request, "Vehicle listing suspended.")
    elif action == "archive":
        if vehicle.rental_bookings.filter(status__in=["confirmed", "in_progress", "pending_approval", "awaiting_payment"]).exists():
            messages.error(request, "This vehicle has active bookings. Resolve them before archiving.")
        else:
            vehicle.status = Vehicle.Status.ARCHIVED
            vehicle.is_verified = False
            vehicle.save()
            log_audit(request.user, "vehicle.archived", target=vehicle, description=reason, request=request)
            messages.success(request, "Vehicle archived.")
    elif action == "feature":
        vehicle.is_featured = not vehicle.is_featured
        vehicle.save(update_fields=["is_featured", "updated_at"])
        messages.success(request, "Featured status updated.")
    elif action == "document_approve":
        document = get_object_or_404(VehicleDocument, pk=_parse_int(request.POST.get("document_id")), vehicle=vehicle)
        document.status = VehicleDocument.ReviewStatus.VERIFIED
        document.verified_by = request.user
        document.verified_at = timezone.now()
        document.review_notes = request.POST.get("notes", "")
        document.save()
        log_audit(request.user, "vehicle.document_verified", target=vehicle, description=document.title, request=request)
        messages.success(request, "Document verified.")
    elif action == "document_reject":
        document = get_object_or_404(VehicleDocument, pk=_parse_int(request.POST.get("document_id")), vehicle=vehicle)
        document.status = VehicleDocument.ReviewStatus.REJECTED
        document.verified_by = request.user
        document.verified_at = timezone.now()
        document.review_notes = reason
        document.save()
        log_audit(request.user, "vehicle.document_rejected", target=vehicle, description=reason, request=request)
        notify(
            vehicle.provider.user,
            kind="provider_verification",
            title=f"Vehicle document rejected: {document.title}",
            body=f"Reason: {reason or 'Not specified'}. Upload a corrected document for {vehicle.title}.",
            url=reverse("dashboard:provider_vehicle_documents", args=[vehicle.pk]),
        )
        messages.success(request, "Document rejected.")
    else:
        messages.error(request, "Unknown action.")
    next_url = request.POST.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect("dashboard:admin_vehicles")


# --------------------------------------------------------------------------- #
# Bookings and trips
# --------------------------------------------------------------------------- #
@admin_required
def admin_rentals(request):
    qs = RentalBooking.objects.select_related("customer", "provider", "vehicle")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(reference__icontains=q) | Q(customer__email__icontains=q) | Q(provider__business_name__icontains=q) | Q(vehicle__registration_number__icontains=q))
    page, bookings = _paginate(request, qs.order_by("-created_at"))
    return render(
        request, "dashboard/admin/rentals.html",
        {"dashboard_role": "admin", "page": page, "bookings": bookings, "params": request.GET, "statuses": RentalBooking.Status.choices},
    )


@admin_required
def admin_trips(request):
    qs = TransportTrip.objects.select_related("provider", "route", "route__origin", "route__destination", "vehicle")
    status = request.GET.get("status", "")
    q = request.GET.get("q", "").strip()
    if status:
        qs = qs.filter(status=status)
    if q:
        qs = qs.filter(Q(route__origin__name__icontains=q) | Q(route__destination__name__icontains=q) | Q(provider__business_name__icontains=q))
    page, trips = _paginate(request, qs.order_by("-departure_time"), per_page=20)
    return render(
        request, "dashboard/admin/trips.html",
        {"dashboard_role": "admin", "page": page, "trips": trips, "params": request.GET, "statuses": TransportTrip.Status.choices},
    )


@admin_required
def admin_reservations(request):
    qs = PassengerBooking.objects.select_related("customer", "provider", "trip__route")
    status = request.GET.get("status", "")
    if status:
        qs = qs.filter(status=status)
    page, bookings = _paginate(request, qs.order_by("-created_at"))
    return render(
        request, "dashboard/admin/reservations.html",
        {"dashboard_role": "admin", "page": page, "bookings": bookings, "params": request.GET, "statuses": PassengerBooking.Status.choices},
    )


# --------------------------------------------------------------------------- #
# Payments, refunds, commissions, settlements
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Platform configuration
# --------------------------------------------------------------------------- #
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
