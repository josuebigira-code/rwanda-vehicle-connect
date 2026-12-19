"""Drivers views."""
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
def provider_drivers(request):
    provider = request.user.provider_profile
    form = DriverForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        driver = form.save(commit=False)
        driver.provider = provider
        driver.save()
        messages.success(request, "Driver added.")
        return redirect("dashboard:provider_drivers")
    return render(
        request,
        "dashboard/provider/drivers.html",
        {"dashboard_role": "provider", "form": form, "drivers": provider.drivers.all()},
    )



@provider_required
def provider_driver_edit(request, pk):
    provider = request.user.provider_profile
    driver = get_object_or_404(Driver, pk=pk, provider=provider)
    form = DriverForm(request.POST or None, instance=driver)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Driver updated.")
        return redirect("dashboard:provider_drivers")
    return render(
        request,
        "dashboard/provider/driver_form.html",
        {"dashboard_role": "provider", "form": form, "driver": driver},
    )



@provider_required
@require_POST
def provider_driver_delete(request, pk):
    provider = request.user.provider_profile
    driver = get_object_or_404(Driver, pk=pk, provider=provider)
    upcoming = driver.trips.filter(departure_time__gte=timezone.now()).exclude(status=TransportTrip.Status.CANCELLED).exists()
    if upcoming:
        messages.error(request, "This driver is assigned to upcoming trips. Reassign those trips first.")
    else:
        driver.delete()
        messages.success(request, "Driver removed.")
    return redirect("dashboard:provider_drivers")



