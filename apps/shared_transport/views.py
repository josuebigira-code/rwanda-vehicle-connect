from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView, TemplateView

from apps.locations.models import Place
from apps.payments.models import Payment
from apps.providers.models import ProviderProfile
from .forms import SeatHoldForm, TripForm, TripStatusForm
from .models import (
    BookingTicket,
    PassengerBooking,
    RecurringTripSchedule,
    TransportRoute,
    TransportTrip,
)
from .services import (
    TripError,
    cancel_passenger_booking,
    check_in_ticket,
    generate_trips_from_schedule,
    hold_seats,
    release_expired_holds,
    search_trips,
    update_trip,
    update_trip_status,
)


class TransportSearchView(TemplateView):
    template_name = "shared_transport/search.html"

    def get_context_data(self, **kwargs):
        from django.db.models import Count, Q
        from django.utils import timezone

        ctx = super().get_context_data(**kwargs)
        now = timezone.now()
        ctx["places"] = Place.objects.filter(is_active=True).select_related("district").order_by("is_featured", "name")
        ctx["featured_places"] = Place.objects.filter(is_active=True, is_featured=True).order_by("name")
        ctx["popular_routes"] = (
            TransportRoute.objects.filter(is_active=True)
            .annotate(upcoming=Count("trips", filter=Q(trips__departure_time__gte=now)))
            .filter(upcoming__gt=0)
            .select_related("origin", "destination")
            .order_by("-upcoming")[:8]
        )
        ctx["today"] = timezone.localdate().isoformat()
        ctx["params"] = self.request.GET
        return ctx


class TripListView(ListView):
    template_name = "shared_transport/trips.html"
    context_object_name = "trips"
    paginate_by = 10

    def get_queryset(self):
        qs, info = search_trips(self.request.GET)
        self.search_info = info
        return qs

    def get_template_names(self):
        if self.request.headers.get("HX-Request"):
            return ["shared_transport/partials/trip_results.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from django.utils import timezone

        info = getattr(self, "search_info", {})
        ctx["info"] = info
        ctx["params"] = self.request.GET
        ctx["places"] = Place.objects.filter(is_active=True).select_related("district").order_by("name")
        ctx["today"] = timezone.localdate().isoformat()
        ctx["result_count"] = ctx["paginator"].count if ctx.get("paginator") else len(ctx["trips"])
        return ctx


class TripDetailView(DetailView):
    template_name = "shared_transport/trip_detail.html"
    context_object_name = "trip"

    def get_queryset(self):
        return (
            TransportTrip.objects.select_related(
                "provider", "provider__district", "provider__user", "route", "route__origin", "route__destination",
                "vehicle", "vehicle__category", "driver", "pickup_place",
            )
            .prefetch_related("seats", "stops__place", "route__stops__place")
        )

    def get_object(self, queryset=None):
        trip = super().get_object(queryset)
        # Lazily clean up expired holds so the seat map is always accurate.
        release_expired_holds()
        return trip

    def get_context_data(self, **kwargs):
        from django.utils import timezone

        from apps.reviews.models import Review

        ctx = super().get_context_data(**kwargs)
        trip = self.object
        seats = list(trip.seats.all())
        ctx["seats"] = seats
        ctx["seat_rows"] = _seat_rows(seats)
        ctx["available_seats"] = [s for s in seats if s.status == "available"]
        ctx["seats_remaining"] = trip.seats_remaining
        ctx["hold_form"] = SeatHoldForm(initial={"contact_phone": getattr(self.request.user, "phone", "") or ""})
        user = self.request.user
        ctx["is_owner"] = user.is_authenticated and (trip.provider.user_id == user.pk or user.is_platform_admin)
        ctx["is_bookable"] = trip.is_bookable
        ctx["now"] = timezone.now()
        from apps.core.services import estimate_carbon_kg

        ctx["carbon_kg"] = estimate_carbon_kg(trip.route.distance_km, trip.total_seats)
        ctx["reviews"] = Review.objects.filter(provider=trip.provider, is_published=True).select_related("author")[:5]
        ctx["user_bookings"] = (
            PassengerBooking.objects.filter(trip=trip, customer=user)
            .exclude(status__in=[PassengerBooking.Status.EXPIRED, PassengerBooking.Status.CANCELLED])
            if user.is_authenticated
            else []
        )
        return ctx


def _seat_rows(seats):
    """Group seats into rows of four for the seat map."""
    rows = []
    for index in range(0, len(seats), 4):
        rows.append(seats[index : index + 4])
    return rows


@login_required
@require_POST
def trip_hold(request, pk):
    trip = get_object_or_404(TransportTrip.objects.select_related("provider__user", "route"), pk=pk)
    form = SeatHoldForm(request.POST)
    selected = request.POST.getlist("seats")
    if not selected:
        messages.error(request, "Select at least one seat on the seat map.")
        return redirect(f"{trip.get_absolute_url()}#seats")
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(f"{trip.get_absolute_url()}#seats")
    passenger_names = {}
    for key, value in request.POST.items():
        if key.startswith("passenger_name_"):
            passenger_names[key.replace("passenger_name_", "")] = value.strip()
    try:
        booking = hold_seats(
            trip=trip,
            customer=request.user,
            seat_numbers=selected,
            passenger_names=passenger_names,
            contact_phone=form.cleaned_data.get("contact_phone", ""),
            payment_method=form.cleaned_data["payment_method"],
        )
    except TripError as exc:
        messages.error(request, str(exc))
        return redirect(f"{trip.get_absolute_url()}#seats")

    payment = getattr(booking, "pending_payment", None)
    if payment is not None and payment.checkout_url:
        return redirect(payment.checkout_url)
    if payment is not None:
        return redirect("payments:pending", reference=payment.reference)
    return redirect("shared_transport:booking_detail", reference=booking.reference)


class BookingDetailView(LoginRequiredMixin, DetailView):
    template_name = "shared_transport/booking_detail.html"
    context_object_name = "booking"
    slug_url_kwarg = "reference"
    slug_field = "reference"

    def get_queryset(self):
        booking = (
            PassengerBooking.objects.select_related(
                "trip", "trip__route", "trip__route__origin", "trip__route__destination", "trip__provider",
                "trip__provider__user", "trip__vehicle", "customer", "provider", "provider__user",
            )
            .prefetch_related("seat_reservations", "trip__stops__place")
            .filter(reference=self.kwargs["reference"])
            .first()
        )
        if booking is None:
            raise Http404("Booking not found.")
        user = self.request.user
        if not (user.is_platform_admin or user.pk in (booking.customer_id, booking.provider.user_id)):
            raise Http404("Booking not found.")
        return PassengerBooking.objects.filter(pk=booking.pk)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        booking = self.object
        ctx["trip"] = booking.trip
        ctx["ticket"] = getattr(booking, "ticket", None)
        ctx["reservations"] = booking.seat_reservations.select_related("trip_seat").order_by("seat_number")
        ctx["payments"] = booking.payments.select_related("provider").prefetch_related("refunds")
        ctx["can_cancel"] = booking.can_cancel and (
            self.request.user.pk in (booking.customer_id, booking.provider.user_id) or self.request.user.is_platform_admin
        )
        ctx["can_review"] = booking.can_review and self.request.user.pk == booking.customer_id
        ctx["is_provider_view"] = self.request.user.pk == booking.provider.user_id
        try:
            ctx["review"] = booking.review
        except Exception:
            ctx["review"] = None
        return ctx


@login_required
@require_POST
def booking_cancel(request, reference):
    booking = get_object_or_404(
        PassengerBooking.objects.select_related("customer", "provider__user", "trip__route"), reference=reference
    )
    if not (
        request.user.is_platform_admin
        or request.user.pk in (booking.customer_id, booking.provider.user_id)
    ):
        raise Http404("Booking not found.")
    try:
        cancel_passenger_booking(booking, request.user, reason=request.POST.get("reason", "").strip())
        messages.success(request, f"Booking {booking.reference} was cancelled.")
    except TripError as exc:
        messages.error(request, str(exc))
    return redirect(booking.get_absolute_url())


@login_required
def provider_manifest(request, pk):
    trip = get_object_or_404(
        TransportTrip.objects.select_related("provider__user", "route", "vehicle", "driver"), pk=pk
    )
    if not (trip.provider.user_id == request.user.pk or request.user.is_platform_admin):
        raise Http404("Trip not found.")
    release_expired_holds()
    bookings = (
        PassengerBooking.objects.filter(trip=trip)
        .exclude(status__in=[PassengerBooking.Status.EXPIRED])
        .select_related("customer", "ticket")
        .prefetch_related("seat_reservations")
        .order_by("-created_at")
    )
    checked_in = sum(
        1
        for b in bookings
        if hasattr(b, "ticket") and b.ticket.checked_in_at is not None
    )
    return render(
        request,
        "shared_transport/manifest.html",
        {
            "dashboard_role": "admin" if request.user.pk != trip.provider.user_id else "provider",
            "trip": trip,
            "bookings": bookings,
            "status_form": TripStatusForm(initial={"status": trip.status}),
            "allowed_transitions": __import__("apps.shared_transport.services", fromlist=["allowed_status_transitions"]).allowed_status_transitions(trip.status),
            "seats": trip.seats.all(),
            "checked_in_count": checked_in,
            "is_admin_view": request.user.pk != trip.provider.user_id,
        },
    )


@login_required
@require_POST
def provider_trip_status(request, pk):
    trip = get_object_or_404(TransportTrip.objects.select_related("provider__user", "route"), pk=pk)
    if not (trip.provider.user_id == request.user.pk or request.user.is_platform_admin):
        raise Http404("Trip not found.")
    form = TripStatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid status.")
        return redirect("shared_transport:provider_manifest", pk=trip.pk)
    try:
        update_trip_status(
            trip,
            form.cleaned_data["status"],
            request.user,
            note=form.cleaned_data.get("note", ""),
            delay_minutes=form.cleaned_data.get("delay_minutes") if form.cleaned_data["status"] == "delayed" else None,
        )
        messages.success(request, f"Trip marked as {form.cleaned_data['status']}.")
    except TripError as exc:
        messages.error(request, str(exc))
    return redirect("shared_transport:provider_manifest", pk=trip.pk)


@login_required
@require_POST
def provider_ticket_check_in(request, pk):
    ticket = get_object_or_404(BookingTicket.objects.select_related("booking__trip__provider__user"), pk=pk)
    try:
        check_in_ticket(ticket, request.user, notes=request.POST.get("notes", ""))
        messages.success(request, f"Ticket {ticket.ticket_number} checked in.")
    except TripError as exc:
        messages.error(request, str(exc))
    return redirect("shared_transport:provider_manifest", pk=ticket.booking.trip_id)
