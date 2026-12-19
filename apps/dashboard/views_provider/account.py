"""Account views."""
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
def provider_finance(request):
    provider = request.user.provider_profile
    commissions = provider.commissions.select_related("rental_booking", "passenger_booking", "settlement").order_by("-created_at")
    payments = provider.payments_received.select_related("payer", "rental_booking", "passenger_booking").order_by("-created_at")[:50]
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "commissions": commissions,
        "settlements": provider.settlements.all().order_by("-created_at"),
        "payments": payments,
        "owed": provider.commissions.filter(status=Commission.Status.ACCRUED).aggregate(t=Sum("amount"))["t"] or 0,
        "settled": provider.commissions.filter(status=Commission.Status.SETTLED).aggregate(t=Sum("amount"))["t"] or 0,
        "reversed": provider.commissions.filter(status=Commission.Status.REVERSED).aggregate(t=Sum("amount"))["t"] or 0,
    }
    return render(request, "dashboard/provider/finance.html", context)



@provider_required
def provider_subscription(request):
    provider = request.user.provider_profile
    if request.method == "POST":
        form = SubscribeForm(request.POST)
        if form.is_valid():
            plan = form.cleaned_data["plan"]
            method = form.cleaned_data.get("method") or Payment.Method.MTN_MOMO
            try:
                subscription, payment = start_subscription(provider, plan, request.user, method=method)
            except ValueError as exc:
                messages.error(request, str(exc))
            else:
                if payment is None:
                    messages.success(request, f"Your {plan.name} plan is active.")
                    return redirect("dashboard:provider_subscription")
                if payment.checkout_url:
                    return redirect(payment.checkout_url)
                if payment.status == Payment.Status.PROCESSING:
                    return redirect("payments:pending", reference=payment.reference)
                messages.error(request, payment.failure_reason or "The payment could not start.")
                return redirect("payments:return", reference=payment.reference)
        else:
            messages.error(request, "Choose a plan to subscribe.")
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "subscription": get_active_subscription(provider),
        "plans": SubscriptionPlan.objects.filter(is_active=True).order_by("sort_order", "price"),
        "history": provider.subscriptions.select_related("plan").order_by("-created_at")[:10],
        "form": SubscribeForm(),
        "vehicle_usage": vehicle_usage_for(provider),
        "vehicle_limit": vehicle_limit_for(provider),
        "trips_used": trips_used_this_month(provider),
    }
    return render(request, "dashboard/provider/subscription.html", context)



@provider_required
def provider_verification(request):
    provider = request.user.provider_profile
    profile_form = ProviderProfileForm(instance=provider)
    credential_form = CredentialForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "profile":
            profile_form = ProviderProfileForm(request.POST, instance=provider)
            if profile_form.is_valid():
                profile_form.save()
                messages.success(request, "Provider profile updated.")
                return redirect("dashboard:provider_verification")
        elif action == "document":
            credential_form = CredentialForm(request.POST, request.FILES)
            if credential_form.is_valid():
                credential = credential_form.save(commit=False)
                credential.provider = provider
                credential.status = ProviderCredential.ReviewStatus.PENDING
                credential.save()
                log_audit(request.user, "provider.document_uploaded", target=provider, description=credential.title, request=request)
                notify_admins(
                    kind="provider_verification",
                    title=f"New document from {provider.display_name}",
                    body=f"{credential.title} was uploaded for review.",
                    url=reverse("dashboard:admin_provider_detail", args=[provider.pk]),
                )
                messages.success(request, "Document uploaded. Our team will review it. Documents are kept private.")
                return redirect("dashboard:provider_verification")
        elif action == "request_review":
            try:
                resubmit_provider(provider, request.user)
                messages.success(request, "Your application was resubmitted for review.")
            except ValueError as exc:
                messages.error(request, str(exc))
            return redirect("dashboard:provider_verification")
        else:
            raise Http404("Unknown action.")
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "profile_form": profile_form,
        "credential_form": credential_form,
        "credentials": provider.credentials.all(),
        "verifications": provider.verifications.select_related("acted_by")[:20],
        "issues": compliance_issues(provider),
    }
    return render(request, "dashboard/provider/verification.html", context)



@provider_required
def provider_insurance(request):
    provider = request.user.provider_profile
    form = VehicleInsuranceForm(request.POST or None, request.FILES or None)
    form.provider = provider
    form.fields["vehicle"].queryset = provider.vehicles.exclude(status=Vehicle.Status.ARCHIVED).order_by("make", "model")
    if request.method == "POST" and form.is_valid():
        insurance = form.save()
        log_audit(request.user, "insurance.added", target=insurance, description=insurance.policy_number, request=request)
        messages.success(request, "Insurance policy saved.")
        return redirect("dashboard:provider_insurance")
    insurances = VehicleInsurance.objects.filter(vehicle__provider=provider).select_related("vehicle")
    return render(
        request,
        "dashboard/provider/insurance.html",
        {"dashboard_role": "provider", "provider": provider, "insurances": insurances, "form": form},
    )



