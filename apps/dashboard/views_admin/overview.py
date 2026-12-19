"""Overview views."""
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



