"""Bookings views."""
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



@provider_required
def provider_reviews(request):
    provider = request.user.provider_profile
    reviews = provider.reviews.select_related("author", "vehicle").order_by("-created_at")
    return render(
        request,
        "dashboard/provider/reviews.html",
        {"dashboard_role": "provider", "reviews": reviews, "rating": provider.rating_average, "rating_count": provider.rating_count, "reply_form": ReviewReplyForm()},
    )



