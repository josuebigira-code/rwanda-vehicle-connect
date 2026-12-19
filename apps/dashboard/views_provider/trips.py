"""Trips views."""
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
def provider_trips(request):
    provider = request.user.provider_profile
    now = timezone.now()
    trips = provider.trips.select_related("route", "route__origin", "route__destination", "vehicle", "driver").annotate()
    tab = request.GET.get("tab", "upcoming")
    if tab == "past":
        trips = trips.filter(departure_time__lt=now).order_by("-departure_time")
    else:
        trips = trips.filter(departure_time__gte=now).order_by("departure_time")
    from apps.shared_transport.forms import RecurringScheduleForm

    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "trips": trips,
        "tab": tab,
        "issues": compliance_issues(provider),
        "trips_used": trips_used_this_month(provider),
        "schedules": provider.recurring_schedules.select_related("route", "route__origin", "route__destination"),
        "recurring_form": RecurringScheduleForm(provider=provider),
    }
    return render(request, "dashboard/provider/trips.html", context)



@provider_required
def provider_trip_create(request):
    provider = request.user.provider_profile
    form = TripForm(request.POST or None, provider=provider)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            trip = create_trip(
                provider=provider,
                route=data["route"],
                departure_time=data["departure_time"],
                total_seats=data["total_seats"],
                fare=data["fare"],
                vehicle=data.get("vehicle"),
                driver=data.get("driver"),
                expected_arrival_time=data.get("expected_arrival_time") or None,
                booking_deadline=data.get("booking_deadline") or None,
                pickup_location=data.get("pickup_location", ""),
                pickup_place=data.get("pickup_place"),
                actor=request.user,
            )
        except TripError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Trip published. Passengers can now find and book seats.")
            return redirect("shared_transport:provider_manifest", pk=trip.pk)
    return render(
        request,
        "dashboard/provider/trip_form.html",
        {"dashboard_role": "provider", "form": form, "trip": None, "provider": provider, "issues": compliance_issues(provider)},
    )



@provider_required
def provider_trip_edit(request, pk):
    provider = request.user.provider_profile
    trip = get_object_or_404(TransportTrip, pk=pk, provider=provider)
    initial = {
        "route": trip.route_id,
        "departure_time": timezone.localtime(trip.departure_time),
        "expected_arrival_time": timezone.localtime(trip.expected_arrival_time) if trip.expected_arrival_time else None,
        "vehicle": trip.vehicle_id,
        "driver": trip.driver_id,
        "total_seats": trip.total_seats,
        "fare": trip.fare,
        "booking_deadline": timezone.localtime(trip.booking_deadline),
        "pickup_location": trip.pickup_location,
        "pickup_place": trip.pickup_place_id,
    }
    form = TripForm(request.POST or None, provider=provider, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            update_trip(
                trip,
                request.user,
                departure_time=data["departure_time"],
                expected_arrival_time=data.get("expected_arrival_time") or None,
                vehicle=data.get("vehicle"),
                driver=data.get("driver"),
                total_seats=data["total_seats"],
                fare=data["fare"],
                booking_deadline=data.get("booking_deadline") or trip.booking_deadline,
                pickup_location=data.get("pickup_location", ""),
                pickup_place=data.get("pickup_place"),
            )
        except TripError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, "Trip updated. Passengers were notified if the departure time changed.")
            return redirect("shared_transport:provider_manifest", pk=trip.pk)
    return render(
        request,
        "dashboard/provider/trip_form.html",
        {"dashboard_role": "provider", "form": form, "trip": trip, "provider": provider, "issues": compliance_issues(provider)},
    )



@provider_required
@require_POST
def provider_recurring_create(request):
    provider = request.user.provider_profile
    form = RecurringScheduleForm(request.POST, provider=provider)
    if form.is_valid():
        data = form.cleaned_data
        schedule = RecurringTripSchedule.objects.create(
            provider=provider,
            route=data["route"],
            vehicle=data.get("vehicle"),
            driver=data.get("driver"),
            weekdays=data["weekdays"],
            departure_time=data["departure_time"],
            fare=data["fare"],
            total_seats=data["total_seats"],
            booking_deadline_minutes=data["booking_deadline_minutes"],
            pickup_location=data.get("pickup_location", ""),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
        )
        try:
            created = generate_trips_from_schedule(schedule, actor=request.user)
            messages.success(request, f"Recurring schedule saved. {len(created)} trip(s) generated for the next 7 days.")
        except TripError as exc:
            messages.warning(request, f"Schedule saved, but trips could not be generated yet: {exc}")
    else:
        messages.error(request, "Check the recurring schedule form: " + "; ".join(f"{k}: {v[0]}" for k, v in form.errors.items()))
    return redirect("dashboard:provider_trips")



@login_required
@require_POST
def provider_recurring_generate(request, pk):
    provider = request.user.provider_profile
    schedule = get_object_or_404(RecurringTripSchedule, pk=pk, provider=provider)
    try:
        created = generate_trips_from_schedule(schedule, actor=request.user)
        messages.success(request, f"{len(created)} trip(s) generated.")
    except TripError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:provider_trips")



