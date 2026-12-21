"""Overview views."""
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



from .common import _month_starts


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


@provider_required
def provider_analytics(request):
    """Detailed analytics and earnings breakdown for a provider."""
    provider = request.user.provider_profile
    now = timezone.now()
    rental_bookings = provider.rental_bookings.select_related("customer", "vehicle", "vehicle__category")
    reservations = provider.passenger_bookings.select_related("customer", "trip__route")
    revenue_statuses = [RentalBooking.Status.CONFIRMED, RentalBooking.Status.IN_PROGRESS, RentalBooking.Status.COMPLETED]
    revenue_rentals = rental_bookings.filter(status__in=revenue_statuses).aggregate(t=Sum("total_amount"))["t"] or 0
    revenue_trips = reservations.filter(
        status__in=[PassengerBooking.Status.CONFIRMED, PassengerBooking.Status.COMPLETED]
    ).aggregate(t=Sum("total_fare"))["t"] or 0
    # Top vehicles by bookings.
    from django.db.models import Count

    top_vehicles = (
        rental_bookings.filter(status__in=revenue_statuses)
        .values("vehicle__make", "vehicle__model")
        .annotate(bookings=Count("id"), revenue=Sum("total_amount"))
        .order_by("-revenue")[:8]
    )
    # Top routes by reservations.
    top_routes = (
        reservations.filter(status__in=[PassengerBooking.Status.CONFIRMED, PassengerBooking.Status.COMPLETED])
        .values("trip__route__origin__name", "trip__route__destination__name")
        .annotate(bookings=Count("id"), revenue=Sum("total_fare"))
        .order_by("-revenue")[:8]
    )
    context = {
        "dashboard_role": "provider",
        "provider": provider,
        "revenue_rentals": revenue_rentals,
        "revenue_trips": revenue_trips,
        "total_revenue": revenue_rentals + revenue_trips,
        "rental_booking_count": rental_bookings.count(),
        "reservation_count": reservations.count(),
        "commission_owed": provider.commissions.filter(status=Commission.Status.ACCRUED).aggregate(t=Sum("amount"))["t"] or 0,
        "commission_settled": provider.commissions.filter(status=Commission.Status.SETTLED).aggregate(t=Sum("amount"))["t"] or 0,
        "top_vehicles": top_vehicles,
        "top_routes": top_routes,
    }
    return render(request, "dashboard/provider/analytics.html", context)



