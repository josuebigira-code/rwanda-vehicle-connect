"""Vehicles views."""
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



