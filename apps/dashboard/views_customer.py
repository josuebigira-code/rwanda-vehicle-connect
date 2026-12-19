"""Customer dashboard views."""
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from apps.payments.models import Payment
from apps.rentals.models import RentalBooking
from apps.reviews.models import Review
from apps.route_requests.models import RouteRequest
from apps.shared_transport.models import PassengerBooking
from apps.vehicles.models import SavedVehicle


@login_required
def customer_home(request):
    user = request.user
    now = timezone.now()
    rental_bookings = RentalBooking.objects.filter(customer=user).select_related("vehicle", "provider", "vehicle__category")
    passenger_bookings = PassengerBooking.objects.filter(customer=user).select_related("trip__route", "provider")
    payments = Payment.objects.filter(payer=user)

    upcoming_rentals = rental_bookings.filter(
        status__in=[RentalBooking.Status.CONFIRMED, RentalBooking.Status.PENDING_APPROVAL, RentalBooking.Status.AWAITING_PAYMENT],
        end_date__gte=timezone.localdate(),
    ).order_by("start_date")[:3]
    upcoming_trips = passenger_bookings.filter(
        status=PassengerBooking.Status.CONFIRMED, trip__departure_time__gte=now
    ).order_by("trip__departure_time")[:3]
    context = {
        "dashboard_role": "customer",
        "upcoming_rentals": upcoming_rentals,
        "upcoming_trips": upcoming_trips,
        "recent_bookings": rental_bookings[:5],
        "recent_trips": passenger_bookings[:5],
        "total_rentals": rental_bookings.count(),
        "total_trips": passenger_bookings.count(),
        "total_paid": payments.filter(status__in=[Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED]).aggregate(t=Sum("amount"))["t"] or 0,
        "saved_count": SavedVehicle.objects.filter(user=user).count(),
        "review_count": Review.objects.filter(author=user).count(),
        "open_requests": RouteRequest.objects.filter(customer=user, status=RouteRequest.Status.OPEN).count(),
        "loyalty_account": getattr(user, "loyalty_account", None),
    }
    return render(request, "dashboard/customer/home.html", context)


@login_required
def customer_rentals(request):
    status = request.GET.get("status", "")
    qs = RentalBooking.objects.filter(customer=request.user).select_related("vehicle", "provider", "vehicle__category").prefetch_related("vehicle__images")
    if status:
        qs = qs.filter(status=status)
    return render(
        request,
        "dashboard/customer/rentals.html",
        {"dashboard_role": "customer", "bookings": qs, "status_filter": status, "statuses": RentalBooking.Status.choices},
    )


@login_required
def customer_trips(request):
    status = request.GET.get("status", "")
    qs = PassengerBooking.objects.filter(customer=request.user).select_related(
        "trip__route__origin", "trip__route__destination", "provider", "trip", "ticket"
    )
    if status:
        qs = qs.filter(status=status)
    return render(
        request,
        "dashboard/customer/trips.html",
        {"dashboard_role": "customer", "bookings": qs, "status_filter": status, "statuses": PassengerBooking.Status.choices},
    )


@login_required
def customer_tickets(request):
    now = timezone.now()
    bookings = (
        PassengerBooking.objects.filter(customer=request.user, status=PassengerBooking.Status.CONFIRMED)
        .select_related("trip__route__origin", "trip__route__destination", "provider", "ticket", "trip")
        .prefetch_related("seat_reservations")
        .order_by("trip__departure_time")
    )
    upcoming = [b for b in bookings if b.trip.departure_time >= now]
    past = [b for b in bookings if b.trip.departure_time < now]
    return render(request, "dashboard/customer/tickets.html", {"dashboard_role": "customer", "upcoming": upcoming, "past": past})


@login_required
def customer_payments(request):
    payments = Payment.objects.filter(payer=request.user).select_related("provider", "rental_booking", "passenger_booking").prefetch_related("refunds")
    return render(request, "dashboard/customer/payments.html", {"dashboard_role": "customer", "payments": payments})


@login_required
def customer_saved(request):
    saved = SavedVehicle.objects.filter(user=request.user).select_related("vehicle", "vehicle__provider", "vehicle__category", "vehicle__district").prefetch_related("vehicle__images")
    return render(request, "dashboard/customer/saved.html", {"dashboard_role": "customer", "saved": saved})


@login_required
def customer_reviews(request):
    reviews = Review.objects.filter(author=request.user).select_related("provider", "vehicle")
    return render(request, "dashboard/customer/reviews.html", {"dashboard_role": "customer", "reviews": reviews})


@login_required
def customer_requests(request):
    requests_qs = RouteRequest.objects.filter(customer=request.user).select_related("origin", "destination").annotate()
    return render(request, "dashboard/customer/requests.html", {"dashboard_role": "customer", "requests": requests_qs})
