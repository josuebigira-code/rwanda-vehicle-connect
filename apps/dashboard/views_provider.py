"""Provider dashboard views: vehicles, trips, drivers, bookings, finance."""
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
from .decorators import provider_required
from .forms import SubscribeForm


def _month_starts(count=6):
    today = timezone.localdate()
    months = []
    year, month = today.year, today.month
    for _ in range(count):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(months))


# --------------------------------------------------------------------------- #
# Overview
# --------------------------------------------------------------------------- #
@provider_required
def provider_home(request):
    provider = request.user.provider_profile
    now = timezone.now()
    rental_bookings = provider.rental_bookings.select_related("customer", "vehicle", "vehicle__category")
    reservations = provider.passenger_bookings.select_related("customer", "trip__route")
    trips = provider.trips.select_related("route", "route__origin", "route__destination", "vehicle")

    revenue_statuses = [RentalBooking.Status.CONFIRMED, RentalBooking.Status.IN_PROGRESS, RentalBooking.Status.COMPLETED]
    revenue_rentals = rental_bookings.filter(status__in=revenue_statuses).aggregate(t=Sum("total_amount"))["t"] or 0
    revenue_trips = reservations.filter(
        status__in=[PassengerBooking.Status.CONFIRMED, PassengerBooking.Status.COMPLETED]
    ).aggregate(t=Sum("total_fare"))["t"] or 0

    months = _month_starts(6)
    tz = timezone.get_current_timezone()
    labels, rentals_series, trips_series = [], [], []
    for start in months:
        start_dt = timezone.make_aware(timezone.datetime(start.year, start.month, 1), tz)
        next_month = (start.month % 12) + 1
        next_year = start.year + (1 if start.month == 12 else 0)
        end_dt = timezone.make_aware(timezone.datetime(next_year, next_month, 1), tz)
        rentals_series.append(
            float(
                rental_bookings.filter(status__in=revenue_statuses, created_at__gte=start_dt, created_at__lt=end_dt).aggregate(
                    t=Sum("total_amount")
                )["t"]
                or 0
            )
        )
        trips_series.append(
            float(
                reservations.filter(
                    status__in=[PassengerBooking.Status.CONFIRMED, PassengerBooking.Status.COMPLETED],
                    created_at__gte=start_dt,
                    created_at__lt=end_dt,
                ).aggregate(t=Sum("total_fare"))["t"]
                or 0
            )
        )
        labels.append(start.strftime("%b %Y"))

    subscription = get_active_subscription(provider)
    chart_data = {
        "labels": labels,
        "rentals": rentals_series,
        "trips": trips_series,
        "rental_status": {
            "labels": [label for _, label in RentalBooking.Status.choices],
            "values": [rental_bookings.filter(status=value).count() for value, _ in RentalBooking.Status.choices],
        },
    }
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "subscription": subscription,
        "vehicle_count": provider.vehicles.exclude(status=Vehicle.Status.ARCHIVED).count(),
        "active_listings": provider.vehicles.filter(status=Vehicle.Status.ACTIVE).count(),
        "pending_listings": provider.vehicles.filter(status=Vehicle.Status.PENDING).count(),
        "rental_booking_count": rental_bookings.count(),
        "trip_count": trips.count(),
        "reservation_count": reservations.count(),
        "upcoming_trips": trips.filter(
            departure_time__gte=now,
            status__in=[TransportTrip.Status.SCHEDULED, TransportTrip.Status.DELAYED, TransportTrip.Status.BOARDING],
        ).order_by("departure_time")[:5],
        "recent_bookings": rental_bookings[:5],
        "recent_reservations": reservations[:5],
        "total_revenue": revenue_rentals + revenue_trips,
        "revenue_rentals": revenue_rentals,
        "revenue_trips": revenue_trips,
        "commission_owed": provider.commissions.filter(status=Commission.Status.ACCRUED).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_settled": provider.commissions.filter(status=Commission.Status.SETTLED).aggregate(t=Sum("amount"))["t"] or 0,
        "recent_reviews": provider.reviews.select_related("author")[:3],
        "issues": compliance_issues(provider),
        "chart_data": chart_data,
    }
    return render(request, "dashboard/provider/home.html", context)


# --------------------------------------------------------------------------- #
# Vehicles
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Trips
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Drivers
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Bookings and reservations
# --------------------------------------------------------------------------- #
@provider_required
def provider_bookings(request):
    provider = request.user.provider_profile
    status = request.GET.get("status", "")
    qs = provider.rental_bookings.select_related("customer", "vehicle", "vehicle__category").order_by("-created_at")
    if status:
        qs = qs.filter(status=status)
    return render(
        request,
        "dashboard/provider/bookings.html",
        {"dashboard_role": "provider", "bookings": qs, "status_filter": status, "statuses": RentalBooking.Status.choices},
    )


@provider_required
def provider_reservations(request):
    provider = request.user.provider_profile
    status = request.GET.get("status", "")
    qs = provider.passenger_bookings.select_related("customer", "trip__route__origin", "trip__route__destination", "ticket", "trip").order_by("-created_at")
    if status:
        qs = qs.filter(status=status)
    return render(
        request,
        "dashboard/provider/reservations.html",
        {"dashboard_role": "provider", "bookings": qs, "status_filter": status, "statuses": PassengerBooking.Status.choices},
    )


# --------------------------------------------------------------------------- #
# Reviews, finance, subscription, verification
# --------------------------------------------------------------------------- #
@provider_required
def provider_reviews(request):
    provider = request.user.provider_profile
    reviews = provider.reviews.select_related("author", "vehicle").order_by("-created_at")
    return render(
        request,
        "dashboard/provider/reviews.html",
        {"dashboard_role": "provider", "reviews": reviews, "rating": provider.rating_average, "rating_count": provider.rating_count, "reply_form": ReviewReplyForm()},
    )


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


# --------------------------------------------------------------------------- #
# Private document access (owner provider or platform admin only)
# --------------------------------------------------------------------------- #
def _file_response(field_file, filename):
    if not field_file:
        raise Http404("File not found.")
    try:
        return FileResponse(field_file.open("rb"), as_attachment=True, filename=os.path.basename(filename or field_file.name))
    except FileNotFoundError:
        raise Http404("File not found.")


@login_required
def provider_credential_file(request, pk):
    credential = get_object_or_404(ProviderCredential.objects.select_related("provider"), pk=pk)
    if not (request.user.is_platform_admin or credential.provider.user_id == request.user.pk):
        raise Http404("File not found.")
    return _file_response(credential.document, credential.document.name)


@login_required
def provider_vehicle_document_file(request, pk):
    document = get_object_or_404(VehicleDocument.objects.select_related("vehicle__provider"), pk=pk)
    if not (request.user.is_platform_admin or document.vehicle.provider.user_id == request.user.pk):
        raise Http404("File not found.")
    return _file_response(document.file, document.file.name)
