"""Bookings views."""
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



from .common import _paginate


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



