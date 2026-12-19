"""Vehicles views."""
import os
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.services import log_audit
from apps.notifications.services import notify, notify_admins
from apps.payments.models import Commission, Payment, ProviderSettlement
from apps.providers.forms import CredentialForm, DriverForm, ProviderProfileForm
from apps.providers.models import Driver, ProviderCredential, ProviderProfile
from apps.providers.services import compliance_issues, resubmit_provider
from apps.rentals.models import RentalBooking
from apps.reviews.forms import ReviewReplyForm
from apps.reviews.models import Review
from apps.shared_transport.forms import RecurringScheduleForm, TripForm
from apps.shared_transport.models import PassengerBooking, RecurringTripSchedule, TransportTrip
from apps.shared_transport.services import (
    TripError,
    create_trip,
    generate_trips_from_schedule,
    update_trip,
)
from apps.subscriptions.models import ProviderSubscription, SubscriptionPlan
from apps.subscriptions.services import (
    can_add_vehicle,
    get_active_subscription,
    start_subscription,
    trips_used_this_month,
    vehicle_limit_for,
    vehicle_usage_for,
)
from apps.vehicles.forms import (
    VehicleAvailabilityForm,
    VehicleDocumentForm,
    VehicleForm,
    VehicleImageForm,
    VehicleInsuranceForm,
)
from apps.vehicles.models import Vehicle, VehicleAvailability, VehicleDocument, VehicleImage, VehicleInsurance
from apps.vehicles.services import publish_blockers, set_vehicle_pricing
from ..decorators import provider_required
from ..forms import SubscribeForm




@provider_required
def provider_vehicles(request):
    provider = request.user.provider_profile
    vehicles = (
        provider.vehicles.select_related("category", "district", "place")
        .prefetch_related("images", "documents")
        .order_by("-created_at")
    )
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "vehicles": vehicles,
        "vehicle_limit": vehicle_limit_for(provider),
        "vehicle_usage": vehicle_usage_for(provider),
        "can_add": can_add_vehicle(provider),
        "issues": compliance_issues(provider),
    }
    return render(request, "dashboard/provider/vehicles.html", context)



@provider_required
def provider_vehicle_create(request):
    provider = request.user.provider_profile
    if not can_add_vehicle(provider):
        messages.warning(
            request,
            "You reached the vehicle limit of your current plan. Upgrade your subscription to add more vehicles.",
        )
        return redirect("dashboard:provider_subscription")
    form = VehicleForm(request.POST or None, provider=provider)
    if request.method == "POST" and form.is_valid():
        vehicle = form.save(commit=False)
        vehicle.provider = provider
        vehicle.status = Vehicle.Status.PENDING
        vehicle.is_verified = False
        vehicle.approved_at = None
        vehicle.rejection_reason = ""
        vehicle.save()
        set_vehicle_pricing(
            vehicle,
            daily=form.cleaned_data["daily_price"],
            weekly=form.cleaned_data.get("weekly_price"),
            monthly=form.cleaned_data.get("monthly_price"),
        )
        log_audit(request.user, "vehicle.created", target=vehicle, request=request)
        notify_admins(
            kind="system",
            title=f"Vehicle awaiting review: {vehicle.title}",
            body=f"{provider.display_name} submitted {vehicle.title} ({vehicle.registration_number}).",
            url=reverse("dashboard:admin_vehicles"),
        )
        messages.success(
            request,
            "Vehicle saved and submitted for review. Add photos and documents so an administrator can approve it.",
        )
        return redirect("dashboard:provider_vehicle_images", pk=vehicle.pk)
    return render(
        request,
        "dashboard/provider/vehicle_form.html",
        {"dashboard_role": "provider", "form": form, "vehicle": None, "provider": provider},
    )



@provider_required
def provider_vehicle_edit(request, pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    form = VehicleForm(request.POST or None, instance=vehicle, provider=provider)
    if request.method == "POST" and form.is_valid():
        vehicle = form.save(commit=False)
        if vehicle.status == Vehicle.Status.REJECTED:
            vehicle.status = Vehicle.Status.PENDING
            vehicle.rejection_reason = ""
        vehicle.save()
        set_vehicle_pricing(
            vehicle,
            daily=form.cleaned_data["daily_price"],
            weekly=form.cleaned_data.get("weekly_price"),
            monthly=form.cleaned_data.get("monthly_price"),
        )
        log_audit(request.user, "vehicle.updated", target=vehicle, request=request)
        messages.success(request, "Vehicle updated.")
        return redirect("dashboard:provider_vehicles")
    return render(
        request,
        "dashboard/provider/vehicle_form.html",
        {
            "dashboard_role": "provider",
            "form": form,
            "vehicle": vehicle,
            "provider": provider,
            "blockers": publish_blockers(vehicle),
        },
    )



@provider_required
def provider_vehicle_images(request, pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    form = VehicleImageForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        if vehicle.images.count() >= 10:
            messages.error(request, "A vehicle can have at most 10 photographs.")
        else:
            image = form.save(commit=False)
            image.vehicle = vehicle
            if not vehicle.images.exists():
                image.is_primary = True
            image.save()
            messages.success(request, "Photograph uploaded.")
            return redirect("dashboard:provider_vehicle_images", pk=vehicle.pk)
    return render(
        request,
        "dashboard/provider/vehicle_images.html",
        {"dashboard_role": "provider", "vehicle": vehicle, "form": form, "images": vehicle.images.all()},
    )



@provider_required
@require_POST
def provider_image_action(request, pk, image_pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    image = get_object_or_404(VehicleImage, pk=image_pk, vehicle=vehicle)
    action = request.POST.get("action", "")
    if action == "delete":
        image.delete()
        messages.success(request, "Photograph removed.")
    elif action == "primary":
        image.is_primary = True
        image.save()
        messages.success(request, "Main photograph updated.")
    else:
        raise Http404("Unknown action.")
    return redirect("dashboard:provider_vehicle_images", pk=vehicle.pk)



@provider_required
def provider_vehicle_documents(request, pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    form = VehicleDocumentForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        document = form.save(commit=False)
        document.vehicle = vehicle
        document.status = VehicleDocument.ReviewStatus.PENDING
        if not document.title:
            document.title = document.get_doc_type_display()
        document.save()
        log_audit(request.user, "vehicle.document_uploaded", target=vehicle, description=document.title, request=request)
        messages.success(request, "Document uploaded. It stays private and is visible to platform reviewers only.")
        return redirect("dashboard:provider_vehicle_documents", pk=vehicle.pk)
    return render(
        request,
        "dashboard/provider/vehicle_documents.html",
        {"dashboard_role": "provider", "vehicle": vehicle, "form": form, "documents": vehicle.documents.all()},
    )



@provider_required
@require_POST
def provider_document_delete(request, pk, doc_pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    document = get_object_or_404(VehicleDocument, pk=doc_pk, vehicle=vehicle)
    if document.status == VehicleDocument.ReviewStatus.VERIFIED:
        messages.error(request, "Verified documents cannot be deleted. Upload a replacement instead.")
    else:
        document.file.delete(save=False)
        document.delete()
        messages.success(request, "Document removed.")
    return redirect("dashboard:provider_vehicle_documents", pk=vehicle.pk)



@provider_required
def provider_vehicle_availability(request, pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    form = VehicleAvailabilityForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        block = form.save(commit=False)
        block.vehicle = vehicle
        block.created_by = request.user
        block.save()
        messages.success(request, "Unavailable dates saved. Customers cannot book these dates.")
        return redirect("dashboard:provider_vehicle_availability", pk=vehicle.pk)
    return render(
        request,
        "dashboard/provider/vehicle_availability.html",
        {
            "dashboard_role": "provider",
            "vehicle": vehicle,
            "form": form,
            "blocks": vehicle.availability_blocks.all(),
            "today": timezone.localdate().isoformat(),
        },
    )



@provider_required
@require_POST
def provider_block_delete(request, pk, block_pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    block = get_object_or_404(VehicleAvailability, pk=block_pk, vehicle=vehicle)
    block.delete()
    messages.success(request, "Unavailable dates removed.")
    return redirect("dashboard:provider_vehicle_availability", pk=vehicle.pk)



@provider_required
@require_POST
def provider_vehicle_archive(request, pk):
    provider = request.user.provider_profile
    vehicle = get_object_or_404(Vehicle, pk=pk, provider=provider)
    active = vehicle.rental_bookings.filter(
        status__in=[RentalBooking.Status.CONFIRMED, RentalBooking.Status.IN_PROGRESS, RentalBooking.Status.PENDING_APPROVAL, RentalBooking.Status.AWAITING_PAYMENT]
    ).exists()
    if active:
        messages.error(request, "This vehicle has active bookings. Complete or cancel them before archiving.")
    else:
        vehicle.status = Vehicle.Status.ARCHIVED
        vehicle.is_verified = False
        vehicle.save(update_fields=["status", "is_verified", "updated_at"])
        log_audit(request.user, "vehicle.archived", target=vehicle, request=request)
        messages.success(request, "Vehicle archived. It is hidden from customers.")
    return redirect("dashboard:provider_vehicles")



