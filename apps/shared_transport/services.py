"""Shared transport services: trips, seat holds, payment confirmation,
cancellations, tickets and check-in.

Seat holds:
  1. `hold_seats` locks the trip row, validates the deadline/status and creates
     a PENDING_PAYMENT booking with HELD seat reservations that expire after
     `passenger.seat_hold_minutes`.
  2. The customer pays online. A verified payment calls
     `confirm_passenger_booking`, which converts holds to bookings, issues the
     digital ticket and accrues commission.
  3. Expired or failed payments release the seats (`release_expired_holds`,
     `handle_seat_payment_failed`).
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.urls import reverse
from django.utils import timezone

from apps.core.services import (
    create_reference,
    get_commission_rate,
    get_decimal_setting,
    get_int_setting,
    log_audit,
)
from apps.payments.models import Payment
from apps.providers.services import compliance_issues
from apps.vehicles.models import Vehicle
from .models import (
    BookingTicket,
    PassengerBooking,
    PassengerCheckIn,
    RecurringTripSchedule,
    RouteStop,
    SeatReservation,
    TransportRoute,
    TransportTrip,
    TripSeat,
    TripStatusHistory,
    TripStop,
)

Status = TransportTrip.Status
BookingStatus = PassengerBooking.Status


class TripError(Exception):
    """Raised when a trip or seat operation is not allowed."""


def _unique_code(prefix: str, model, field: str = "reference", length: int = 6) -> str:
    for _ in range(20):
        code = create_reference(prefix, length)
        if not model.objects.filter(**{field: code}).exists():
            return code
    raise RuntimeError("Could not generate a unique code.")


# --------------------------------------------------------------------------- #
# Routes and trips
# --------------------------------------------------------------------------- #
@transaction.atomic
def create_route(*, origin, destination, distance_km=None, estimated_minutes=None, description="") -> TransportRoute:
    if origin.pk == destination.pk:
        raise TripError("The origin and destination must be different places.")
    try:
        return TransportRoute.objects.create(
            origin=origin,
            destination=destination,
            distance_km=distance_km,
            estimated_minutes=estimated_minutes,
            description=description,
        )
    except IntegrityError:
        raise TripError("This route already exists.")


@transaction.atomic
def create_trip(
    *,
    provider,
    route: TransportRoute,
    departure_time,
    total_seats: int,
    fare,
    vehicle: Vehicle | None = None,
    driver=None,
    expected_arrival_time=None,
    booking_deadline=None,
    pickup_location: str = "",
    pickup_place=None,
    actor=None,
    is_recurring_generated: bool = False,
    notes: str = "",
) -> TransportTrip:
    """Publish a scheduled trip. Only verified providers can publish."""
    issues = compliance_issues(provider)
    if issues:
        raise TripError(issues[0] if issues else "Your provider account cannot publish trips yet.")
    if not route.is_active:
        raise TripError("This route is not active.")
    now = timezone.now()
    if departure_time <= now:
        raise TripError("The departure time must be in the future.")
    if int(total_seats) <= 0 or int(total_seats) > 80:
        raise TripError("Total seats must be between 1 and 80.")
    fare = Decimal(fare)
    if fare <= 0:
        raise TripError("The fare per seat must be greater than zero.")

    from apps.subscriptions.services import can_publish_trip

    if not can_publish_trip(provider):
        raise TripError(
            "You reached the monthly trip limit of your subscription plan. Upgrade your plan to publish more trips."
        )

    if vehicle is not None:
        if vehicle.provider_id != provider.pk:
            raise TripError("The selected vehicle does not belong to your provider account.")
        if vehicle.status != Vehicle.Status.ACTIVE:
            raise TripError("The selected vehicle is not approved for service yet.")
        if int(total_seats) > vehicle.seats:
            raise TripError(f"This vehicle has {vehicle.seats} seats. Reduce the passenger capacity.")
    if driver is not None:
        if driver.provider_id != provider.pk:
            raise TripError("The selected driver does not belong to your provider account.")
        if not driver.is_available:
            raise TripError("The selected driver is not available or has an expired licence.")

    if booking_deadline is None:
        minutes = get_int_setting("passenger.booking_deadline_minutes", 120)
        booking_deadline = departure_time - timedelta(minutes=minutes)
    if booking_deadline >= departure_time:
        raise TripError("The booking deadline must be before the departure time.")
    if booking_deadline <= now:
        raise TripError("The booking deadline must still be in the future. Choose a later departure or deadline.")

    if expected_arrival_time is None and route.estimated_minutes:
        expected_arrival_time = departure_time + timedelta(minutes=route.estimated_minutes)
    if expected_arrival_time is not None and expected_arrival_time <= departure_time:
        raise TripError("The expected arrival time must be after the departure time.")

    trip = TransportTrip.objects.create(
        provider=provider,
        route=route,
        vehicle=vehicle,
        driver=driver,
        departure_time=departure_time,
        expected_arrival_time=expected_arrival_time,
        total_seats=int(total_seats),
        fare=fare,
        booking_deadline=booking_deadline,
        pickup_location=pickup_location.strip()[:255],
        pickup_place=pickup_place,
        created_by=actor,
        is_recurring_generated=is_recurring_generated,
    )

    # Trip stops follow the route's stop list; fall back to origin and destination.
    route_stops = list(route.stops.select_related("place").all())
    if route_stops:
        for stop in route_stops:
            scheduled = departure_time + timedelta(minutes=stop.minutes_from_origin or 0)
            TripStop.objects.create(
                trip=trip, place=stop.place, stop_order=stop.stop_order, scheduled_time=scheduled,
                fare_from_origin=fare if stop.stop_order == 1 else None,
            )
    else:
        TripStop.objects.create(trip=trip, place=route.origin, stop_order=1, scheduled_time=departure_time, fare_from_origin=fare)
        TripStop.objects.create(
            trip=trip, place=route.destination, stop_order=2, scheduled_time=expected_arrival_time, fare_from_origin=None
        )

    TripSeat.objects.bulk_create([TripSeat(trip=trip, seat_number=n) for n in range(1, trip.total_seats + 1)])
    TripStatusHistory.objects.create(trip=trip, from_status="", to_status=Status.SCHEDULED, changed_by=actor, note=notes or "Trip published")
    log_audit(actor, "trip.published", target=trip, description=f"{trip.route.name} at {trip.departure_time:%Y-%m-%d %H:%M}")
    return trip


@transaction.atomic
def update_trip(trip: TransportTrip, actor, **changes) -> TransportTrip:
    """Update editable trip details before departure. Notifies passengers of changes."""
    locked = TransportTrip.objects.select_for_update().select_related("provider__user", "route", "vehicle", "driver").get(pk=trip.pk)
    if locked.status not in (Status.SCHEDULED, Status.DELAYED) or locked.departure_time <= timezone.now():
        raise TripError("Only upcoming scheduled or delayed trips can be edited.")
    if locked.provider.user_id != actor.pk and not actor.is_platform_admin:
        raise TripError("You can only edit your own trips.")

    now = timezone.now()
    new_departure = changes.get("departure_time", locked.departure_time)
    new_deadline = changes.get("booking_deadline", locked.booking_deadline)
    new_fare = Decimal(changes.get("fare", locked.fare))
    new_seats = int(changes.get("total_seats", locked.total_seats))
    new_vehicle = changes.get("vehicle", locked.vehicle)
    new_driver = changes.get("driver", locked.driver)
    new_arrival = changes.get("expected_arrival_time", locked.expected_arrival_time)

    if new_departure <= now:
        raise TripError("The departure time must be in the future.")
    if new_deadline >= new_departure:
        raise TripError("The booking deadline must be before the departure time.")
    if new_fare <= 0:
        raise TripError("The fare must be greater than zero.")
    if new_seats < locked.seats_taken:
        raise TripError(f"{locked.seats_taken} seats are already booked. Total seats cannot be lower than that.")
    if new_seats > 80:
        raise TripError("Total seats must be between 1 and 80.")
    if new_vehicle is not None:
        if new_vehicle.provider_id != locked.provider_id:
            raise TripError("The vehicle must belong to your provider account.")
        if new_vehicle.status != Vehicle.Status.ACTIVE:
            raise TripError("The selected vehicle is not approved for service.")
        if new_seats > new_vehicle.seats:
            raise TripError(f"This vehicle has only {new_vehicle.seats} seats.")
    if new_driver is not None and new_driver.provider_id != locked.provider_id:
        raise TripError("The driver must belong to your provider account.")
    if new_arrival and new_arrival <= new_departure:
        raise TripError("The expected arrival time must be after the departure time.")

    departure_changed = new_departure != locked.departure_time
    old_departure = locked.departure_time
    shift = new_departure - old_departure

    locked.departure_time = new_departure
    locked.booking_deadline = new_deadline
    locked.fare = new_fare
    locked.total_seats = new_seats
    locked.vehicle = new_vehicle
    locked.driver = new_driver
    locked.expected_arrival_time = new_arrival
    locked.pickup_location = changes.get("pickup_location", locked.pickup_location)[:255]
    if "pickup_place" in changes:
        locked.pickup_place = changes["pickup_place"]
    locked.save()

    # Shift stop times by the same delta and add/remove available seats.
    if shift and not shift == timedelta(0):
        for stop in locked.stops.all():
            if stop.scheduled_time:
                stop.scheduled_time = stop.scheduled_time + shift
                stop.save(update_fields=["scheduled_time"])
    if new_seats > locked.seats.count():
        highest = max(locked.seats.values_list("seat_number", default=[0])) if locked.seats.exists() else 0
        to_create = [TripSeat(trip=locked, seat_number=n) for n in range(highest + 1, new_seats + 1)]
        if to_create:
            TripSeat.objects.bulk_create(to_create)
    elif new_seats < locked.seats.count():
        locked.seats.filter(status=TripSeat.Status.AVAILABLE, seat_number__gt=new_seats).delete()

    if departure_changed:
        from apps.notifications.services import notify

        for booking in locked.bookings.filter(status=BookingStatus.CONFIRMED).select_related("customer"):
            notify(
                booking.customer,
                kind="trip_change",
                title=f"Departure time changed: {locked.route.name}",
                body=(
                    f"Trip {booking.reference} now leaves on {new_departure:%d %b %Y at %H:%M} "
                    f"(was {old_departure:%d %b %Y at %H:%M})."
                ),
                url=booking.get_absolute_url(),
            )
        log_audit(actor, "trip.departure_changed", target=locked, description=f"{old_departure} -> {new_departure}")
    return locked


def allowed_status_transitions(current: str):
    transitions = {
        Status.SCHEDULED: [Status.BOARDING, Status.DEPARTED, Status.DELAYED, Status.CANCELLED],
        Status.DELAYED: [Status.BOARDING, Status.DEPARTED, Status.CANCELLED],
        Status.BOARDING: [Status.DEPARTED, Status.CANCELLED],
        Status.DEPARTED: [Status.ARRIVED],
        Status.ARRIVED: [],
        Status.CANCELLED: [],
    }
    return transitions.get(current, [])


@transaction.atomic
def update_trip_status(trip: TransportTrip, new_status: str, actor, note: str = "", delay_minutes=None) -> TransportTrip:
    """Change trip status following the published operational workflow."""
    if new_status not in Status.values:
        raise TripError("Unknown trip status.")
    locked = TransportTrip.objects.select_for_update().select_related("provider__user", "route").get(pk=trip.pk)
    if locked.provider.user_id != actor.pk and not actor.is_platform_admin:
        raise TripError("You can only update your own trips.")
    current = locked.status
    if new_status == current:
        return locked
    if new_status not in allowed_status_transitions(current):
        raise TripError(f"A {current.replace('_', ' ')} trip cannot be marked as {new_status}.")

    if new_status == Status.CANCELLED and not note.strip():
        raise TripError("Give a reason for cancelling the trip. Passengers will be notified.")
    if new_status == Status.DELAYED and delay_minutes is None and not note.strip():
        raise TripError("Give the delay in minutes or a short note.")
    if new_status == Status.DEPARTED and timezone.now() < locked.departure_time - timedelta(minutes=15):
        # Operational flexibility: departing early needs a note, but is allowed for the provider.
        if not note.strip():
            raise TripError("The trip is not due to depart yet. Add a note to depart early.")

    locked.status = new_status
    if delay_minutes is not None:
        locked.delay_minutes = max(int(delay_minutes), 0)
    locked.status_note = note.strip()[:255]
    if new_status == Status.CANCELLED:
        locked.cancellation_reason = note.strip()[:255]
    locked.save()

    TripStatusHistory.objects.create(trip=locked, from_status=current, to_status=new_status, changed_by=actor, note=note[:255])
    log_audit(actor, f"trip.{new_status}", target=locked, description=note[:300])

    from apps.notifications.services import notify

    if new_status == Status.CANCELLED:
        # Cancel every active booking with a full refund and release the seats.
        bookings = list(
            loaded_trip_bookings(locked).filter(status__in=[BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED])
        )
        for booking in bookings:
            try:
                cancel_passenger_booking(
                    booking,
                    actor=None,
                    reason="Trip cancelled by the provider.",
                    actor_role="system",
                    full_refund=True,
                )
            except TripError:
                continue
        locked.seats.filter(status__in=[TripSeat.Status.AVAILABLE, TripSeat.Status.HELD]).update(status=TripSeat.Status.AVAILABLE)
    elif new_status == Status.DELAYED:
        for booking in loaded_trip_bookings(locked).filter(status=BookingStatus.CONFIRMED):
            notify(
                booking.customer,
                kind="trip_change",
                title=f"Trip delayed: {locked.route.name}",
                body=(
                    f"Your trip {booking.reference} is delayed"
                    + (f" by about {locked.delay_minutes} minutes" if locked.delay_minutes else "")
                    + (f". {note.strip()}" if note.strip() else ".")
                ),
                url=booking.get_absolute_url(),
            )
    return locked


def loaded_trip_bookings(trip):
    return PassengerBooking.objects.filter(trip=trip).select_related("customer", "provider__user", "trip")


def search_trips(params, now=None):
    """Search bookable trips by origin, destination, date and passenger count."""
    now = now or timezone.now()
    qs = (
        TransportTrip.objects.bookable(now)
        .select_related("route", "route__origin", "route__destination", "provider", "vehicle", "vehicle__category")
        .annotate(taken=Count("seats", filter=Q(seats__status__in=("held", "booked"))))
    )
    info = {"origin": None, "destination": None, "date": None, "passengers": 1, "error": ""}

    origin = (params.get("origin") or "").strip()
    destination = (params.get("destination") or "").strip()
    if origin:
        if str(origin).isdigit():
            qs = qs.filter(route__origin_id=int(origin))
            info["origin"] = int(origin)
        else:
            qs = qs.filter(Q(route__origin__name__icontains=origin) | Q(route__origin__district__name__icontains=origin))
            info["origin"] = origin
    if destination:
        if str(destination).isdigit():
            qs = qs.filter(route__destination_id=int(destination))
            info["destination"] = int(destination)
        else:
            qs = qs.filter(
                Q(route__destination__name__icontains=destination)
                | Q(route__destination__district__name__icontains=destination)
            )
            info["destination"] = destination

    date_raw = (params.get("date") or "").strip()
    if date_raw:
        try:
            day = datetime.strptime(date_raw, "%Y-%m-%d").date()
            tz = timezone.get_current_timezone()
            start = timezone.make_aware(datetime.combine(day, time.min), tz)
            end = start + timedelta(days=1)
            qs = qs.filter(departure_time__gte=start, departure_time__lt=end)
            info["date"] = day
        except ValueError:
            info["error"] = "Enter a valid travel date."

    passengers_raw = params.get("passengers") or "1"
    try:
        passengers = max(int(passengers_raw), 1)
    except (TypeError, ValueError):
        passengers = 1
    info["passengers"] = passengers
    qs = qs.filter(total_seats__gte=F("taken") + passengers)

    qs = qs.order_by("departure_time", "fare")
    return qs, info


# --------------------------------------------------------------------------- #
# Seat holds, confirmation, release
# --------------------------------------------------------------------------- #
def _expire_booking_holds(booking: PassengerBooking, *, new_status: str, note: str):
    """Release all HELD reservations of a pending booking."""
    reservations = list(booking.seat_reservations.filter(status=SeatReservation.Status.HELD))
    for reservation in reservations:
        reservation.status = (
            SeatReservation.Status.EXPIRED if new_status == BookingStatus.EXPIRED else SeatReservation.Status.RELEASED
        )
        reservation.held_until = None
        reservation.save(update_fields=["status", "held_until"])
    seat_numbers = [r.seat_number for r in reservations]
    if seat_numbers:
        TripSeat.objects.filter(trip_id=booking.trip_id, seat_number__in=seat_numbers, status=TripSeat.Status.HELD).update(
            status=TripSeat.Status.AVAILABLE
        )
    booking.status = new_status
    booking.save(update_fields=["status", "updated_at"])
    Payment.objects.filter(
        passenger_booking=booking, status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING]
    ).update(status=Payment.Status.CANCELLED, failure_reason=note[:255])


@transaction.atomic
def release_expired_holds(now=None) -> int:
    """Expire seat holds whose payment window passed. Returns number of bookings expired."""
    now = now or timezone.now()
    stale_ids = list(
        SeatReservation.objects.filter(status=SeatReservation.Status.HELD, held_until__lt=now)
        .values_list("booking_id", flat=True)
        .distinct()
    )
    count = 0
    from apps.notifications.services import notify

    for booking in PassengerBooking.objects.select_for_update().select_related("customer", "trip__route").filter(
        pk__in=stale_ids, status=BookingStatus.PENDING_PAYMENT
    ):
        _expire_booking_holds(booking, new_status=BookingStatus.EXPIRED, note="Seat hold expired before payment.")
        count += 1
        notify(
            booking.customer,
            kind="booking_cancelled",
            title=f"Seat hold expired: {booking.reference}",
            body="The seats were released because the payment was not completed in time. You can book again.",
            url=booking.get_absolute_url(),
        )
    # Also expire dangling HELD reservations whose booking is no longer pending.
    SeatReservation.objects.filter(
        status=SeatReservation.Status.HELD, held_until__lt=now
    ).exclude(booking__status=BookingStatus.PENDING_PAYMENT).update(status=SeatReservation.Status.EXPIRED, held_until=None)
    _sync_dangling_seats()
    return count


def _sync_dangling_seats(trip_id=None):
    """Make sure TripSeat status matches its active reservations."""
    qs = TripSeat.objects.filter(status__in=[TripSeat.Status.HELD, TripSeat.Status.BOOKED])
    if trip_id:
        qs = qs.filter(trip_id=trip_id)
    for seat in qs:
        active = seat.reservations.filter(status__in=SeatReservation.ACTIVE_STATUSES).order_by("-status").first()
        if active is None:
            seat.status = TripSeat.Status.AVAILABLE
            seat.save(update_fields=["status"])
        elif active.status == SeatReservation.Status.HELD and seat.status != TripSeat.Status.HELD:
            seat.status = TripSeat.Status.HELD
            seat.save(update_fields=["status"])


def _seat_conflict(trip_id, seat_number, from_order, to_order) -> bool:
    """Segment-aware overlap check (also protects future intermediate-stop bookings)."""
    return SeatReservation.objects.filter(
        trip_id=trip_id,
        seat_number=seat_number,
        status__in=SeatReservation.ACTIVE_STATUSES,
        from_stop_order__lt=to_order,
        to_stop_order__gt=from_order,
    ).exists()


@transaction.atomic
def hold_seats(
    *,
    trip: TransportTrip,
    customer,
    seat_numbers,
    passenger_names=None,
    contact_phone: str = "",
    payment_method: str = Payment.Method.MTN_MOMO,
    notes: str = "",
) -> PassengerBooking:
    """Reserve selected seats for a customer and start the online payment."""
    if not customer.is_authenticated:
        raise TripError("Sign in to book seats.")
    if customer.pk == trip.provider.user_id:
        raise TripError("You cannot book seats on your own trip.")
    passenger_names = passenger_names or {}

    cleaned = []
    for value in seat_numbers or []:
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number not in cleaned:
            cleaned.append(number)
    cleaned.sort()
    if not cleaned:
        raise TripError("Select at least one seat.")
    if len(cleaned) > 10:
        raise TripError("You can book at most 10 seats in one reservation. Make two bookings for larger groups.")
    if payment_method not in (Payment.Method.MTN_MOMO, Payment.Method.AIRTEL_MONEY):
        raise TripError("Choose MTN Mobile Money or Airtel Money to pay online.")

    # Release stale holds first so their seats are visible as available.
    release_expired_holds()

    with transaction.atomic():
        locked_trip = (
            TransportTrip.objects.select_for_update()
            .select_related("provider__user", "route", "route__origin", "route__destination")
            .get(pk=trip.pk)
        )
        now = timezone.now()
        if locked_trip.provider.status != "verified" or not locked_trip.provider.user.is_active:
            raise TripError("This provider is not verified, so seats cannot be booked right now.")
        if locked_trip.status == Status.CANCELLED:
            raise TripError("This trip was cancelled. Choose another departure.")
        if locked_trip.status not in TransportTrip.BOOKABLE_STATUSES:
            raise TripError("This trip is no longer open for booking.")
        if now >= locked_trip.booking_deadline:
            raise TripError(f"Booking for this trip closed on {timezone.localtime(locked_trip.booking_deadline):%d %b %Y at %H:%M}.")
        if now >= locked_trip.departure_time:
            raise TripError("This trip has already departed.")

        seats = {
            seat.seat_number: seat
            for seat in TripSeat.objects.select_for_update().filter(trip=locked_trip, seat_number__in=cleaned)
        }
        missing = [n for n in cleaned if n not in seats]
        if missing:
            raise TripError("Some selected seats do not exist on this trip.")
        unavailable = [n for n, s in seats.items() if s.status != TripSeat.Status.AVAILABLE]
        if unavailable:
            raise TripError(
                "Seat(s) " + ", ".join(str(n) for n in sorted(unavailable)) + " are no longer available. Choose other seats."
            )

        last_order = max(locked_trip.stops.count(), 1)
        for n in cleaned:
            if _seat_conflict(locked_trip.pk, n, 1, last_order + 1):
                raise TripError(f"Seat {n} was just taken by another passenger. Choose another seat.")

        total_fare = Decimal(locked_trip.fare) * len(cleaned)
        hold_minutes = get_int_setting("passenger.seat_hold_minutes", 15)
        hold_until = now + timedelta(minutes=max(hold_minutes, 1))

        booking = PassengerBooking.objects.create(
            reference=_unique_code("PSN", PassengerBooking),
            trip=locked_trip,
            customer=customer,
            provider=locked_trip.provider,
            passenger_count=len(cleaned),
            total_fare=total_fare,
            status=BookingStatus.PENDING_PAYMENT,
            contact_phone=(contact_phone or customer.phone or "")[:20],
            notes=notes.strip()[:255],
            payment_deadline=hold_until,
        )
        try:
            for n in cleaned:
                SeatReservation.objects.create(
                    booking=booking,
                    trip=locked_trip,
                    trip_seat=seats[n],
                    seat_number=n,
                    passenger_name=(passenger_names.get(n) or passenger_names.get(str(n)) or "")[:120],
                    from_stop_order=1,
                    to_stop_order=last_order,
                    status=SeatReservation.Status.HELD,
                    held_until=hold_until,
                )
        except IntegrityError:
            raise TripError("One of the selected seats was just booked by another passenger. Choose other seats.")
        TripSeat.objects.filter(pk__in=[s.pk for s in seats.values()]).update(status=TripSeat.Status.HELD)

        from apps.payments.services import create_payment, initiate_payment

        payment = create_payment(
            payer=customer,
            provider=locked_trip.provider,
            amount=total_fare,
            purpose=Payment.Purpose.BOOKING_PAYMENT,
            method=payment_method,
            passenger_booking=booking,
            notes=f"Seats {cleaned} on trip {locked_trip.pk}",
        )
        payment = initiate_payment(payment)
        if payment.status == Payment.Status.FAILED:
            raise TripError(f"Online payment could not start: {payment.failure_reason or 'gateway unavailable'}")
        booking.pending_payment = payment

    log_audit(
        customer, "passenger.seats_held", target=booking,
        description=f"{booking.reference}: seats {cleaned} on trip {locked_trip.pk}, hold until {hold_until:%H:%M}",
    )
    return booking


def handle_seat_payment_failed(booking: PassengerBooking):
    """Payment failed or could not start: release the held seats."""
    with transaction.atomic():
        locked = PassengerBooking.objects.select_for_update().get(pk=booking.pk)
        if locked.status != BookingStatus.PENDING_PAYMENT:
            return
        _expire_booking_holds(locked, new_status=BookingStatus.EXPIRED, note="Online payment failed.")
    from apps.notifications.services import notify

    notify(
        booking.customer,
        kind="booking_cancelled",
        title=f"Seats released: {booking.reference}",
        body="The seats were released because the online payment did not complete. You can try again.",
        url=booking.get_absolute_url(),
    )


@transaction.atomic
def confirm_passenger_booking(booking: PassengerBooking, payment=None) -> bool:
    """Payment success hook. Returns False if the hold expired or the trip cannot be boarded."""
    locked = PassengerBooking.objects.select_for_update().select_related("trip__route", "provider__user", "customer").get(pk=booking.pk)
    if locked.status == BookingStatus.CONFIRMED:
        return True
    if locked.status != BookingStatus.PENDING_PAYMENT:
        return False
    now = timezone.now()
    trip = TransportTrip.objects.select_for_update().get(pk=locked.trip_id)
    if locked.payment_deadline and now > locked.payment_deadline + timedelta(seconds=30):
        _expire_booking_holds(locked, new_status=BookingStatus.EXPIRED, note="Seat hold expired before payment arrived.")
        return False
    if trip.status in (Status.CANCELLED, Status.DEPARTED, Status.ARRIVED) or not trip.provider.is_verified:
        _expire_booking_holds(locked, new_status=BookingStatus.EXPIRED, note="Trip is no longer available.")
        return False

    reservations = list(locked.seat_reservations.filter(status=SeatReservation.Status.HELD))
    if not reservations:
        locked.status = BookingStatus.EXPIRED
        locked.save(update_fields=["status", "updated_at"])
        return False
    for reservation in reservations:
        reservation.status = SeatReservation.Status.BOOKED
        reservation.held_until = None
        reservation.save(update_fields=["status", "held_until"])
    TripSeat.objects.filter(trip=trip, seat_number__in=[r.seat_number for r in reservations]).update(status=TripSeat.Status.BOOKED)

    locked.status = BookingStatus.CONFIRMED
    locked.confirmed_at = now
    locked.payment_deadline = None
    locked.save(update_fields=["status", "confirmed_at", "payment_deadline", "updated_at"])

    from django.core import signing

    ticket_number = _unique_code("TKT", BookingTicket, field="ticket_number", length=8)
    qr_payload = signing.dumps({"ticket": ticket_number, "booking": locked.reference}, salt="rvc.ticket")
    BookingTicket.objects.create(booking=locked, ticket_number=ticket_number, qr_payload=qr_payload, issued_at=now)

    from apps.payments.services import accrue_commission

    accrue_commission(
        provider=locked.provider,
        booking_amount=locked.total_fare,
        booking_reference=locked.reference,
        passenger_booking=locked,
    )

    log_audit(None, "passenger.booking_confirmed", target=locked, description=f"{locked.reference}: RWF {locked.total_fare:,.0f}")

    from apps.notifications.services import notify

    notify(
        locked.customer,
        kind="booking_confirmed",
        title=f"Ticket issued: {locked.reference}",
        body=(
            f"Your seats on {trip.route.name} departing {timezone.localtime(trip.departure_time):%d %b %Y at %H:%M} "
            f"are confirmed. Ticket number: {ticket_number}."
        ),
        url=locked.get_absolute_url(),
    )
    notify(
        locked.provider.user,
        kind="booking_confirmed",
        title=f"New seat reservation: {locked.reference}",
        body=f"{locked.customer.full_name} booked {locked.passenger_count} seat(s) on {trip.route.name} ({timezone.localtime(trip.departure_time):%d %b %H:%M}).",
        url=reverse("shared_transport:provider_manifest", args=[trip.pk]),
    )
    return True


# --------------------------------------------------------------------------- #
# Cancellations
# --------------------------------------------------------------------------- #
def _release_booked_seats(booking: PassengerBooking, *, trip_cancelled: bool = False):
    for reservation in booking.seat_reservations.filter(status__in=SeatReservation.ACTIVE_STATUSES):
        reservation.status = SeatReservation.Status.CANCELLED
        reservation.held_until = None
        reservation.save(update_fields=["status", "held_until"])
    seat_numbers = list(booking.seat_reservations.filter(status=SeatReservation.Status.CANCELLED).values_list("seat_number", flat=True))
    if seat_numbers:
        new_seat_status = TripSeat.Status.BLOCKED if trip_cancelled else TripSeat.Status.AVAILABLE
        TripSeat.objects.filter(trip_id=booking.trip_id, seat_number__in=seat_numbers).update(status=new_seat_status)


@transaction.atomic
def cancel_passenger_booking(
    booking: PassengerBooking,
    by_user,
    *,
    reason: str = "",
    actor_role: str | None = None,
    full_refund: bool = False,
) -> PassengerBooking:
    """Cancel a passenger booking according to the published policy."""
    with transaction.atomic():
        locked = (
            PassengerBooking.objects.select_for_update()
            .select_related("trip__route", "trip__provider__user", "provider__user", "customer")
            .get(pk=booking.pk)
        )
        if locked.status not in (BookingStatus.PENDING_PAYMENT, BookingStatus.CONFIRMED):
            raise TripError("This booking can no longer be cancelled.")
        trip = locked.trip
        if by_user is not None:
            is_admin = by_user.is_platform_admin
            is_customer = by_user.pk == locked.customer_id
            is_provider = by_user.pk == locked.provider.user_id
            if not (is_admin or is_customer or is_provider):
                raise TripError("You do not have permission to cancel this booking.")
            role = actor_role or ("admin" if is_admin else "provider" if is_provider else "customer")
        else:
            is_customer = False
            role = actor_role or "system"

        was_pending = locked.status == BookingStatus.PENDING_PAYMENT
        now = timezone.now()
        reason = (reason or "").strip()

        # Refund calculation on online payments.
        paid_payments = list(
            locked.payments.filter(status__in=[Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED])
        )
        paid_total = sum((p.refundable_amount for p in paid_payments), Decimal("0"))
        refund_amount = Decimal("0")
        if paid_total > 0 and not was_pending:
            if full_refund or role in ("provider", "admin", "system") or trip.status == Status.CANCELLED:
                refund_amount = paid_total
            else:
                hours_before = (trip.departure_time - now).total_seconds() / 3600
                full_hours = get_int_setting("passenger.cancellation.full_refund_hours", 24)
                partial_percent = get_decimal_setting("passenger.cancellation.partial_refund_percent", "50")
                if hours_before >= full_hours:
                    refund_amount = paid_total
                elif hours_before > 0:
                    refund_amount = (paid_total * partial_percent / Decimal("100")).quantize(Decimal("1"))
                else:
                    refund_amount = Decimal("0")

        if was_pending:
            _expire_booking_holds(locked, new_status=BookingStatus.CANCELLED, note="Cancelled before payment.")
        else:
            locked.status = BookingStatus.CANCELLED
            locked.cancelled_at = now
            locked.save(update_fields=["status", "cancelled_at", "updated_at"])
            _release_booked_seats(locked, trip_cancelled=trip.status == Status.CANCELLED)

        Payment.objects.filter(
            passenger_booking=locked, status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING]
        ).update(status=Payment.Status.CANCELLED, failure_reason="Booking cancelled.")

        from apps.payments.services import reverse_booking_commission

        reverse_booking_commission(passenger_booking=locked)

        if refund_amount > 0:
            from apps.payments.services import process_refund, request_refund

            remaining = Decimal(refund_amount)
            for payment in sorted(paid_payments, key=lambda p: p.created_at):
                if remaining <= 0:
                    break
                portion = min(remaining, payment.refundable_amount)
                if portion <= 0:
                    continue
                try:
                    refund = request_refund(
                        payment, portion, f"Passenger booking {locked.reference} cancelled", requested_by=by_user if by_user else None
                    )
                except ValueError:
                    continue
                process_refund(refund, actor=by_user)
                remaining -= portion

    log_audit(
        by_user, "passenger.booking_cancelled", target=locked,
        description=f"{locked.reference} ({role}): {reason or 'no reason given'}; refund RWF {refund_amount:,.0f}",
    )
    from apps.notifications.services import notify

    notify(
        locked.customer,
        kind="booking_cancelled",
        title=f"Booking cancelled: {locked.reference}",
        body=(
            f"Your seats on {trip.route.name} were cancelled."
            + (f" Reason: {reason}" if reason else "")
            + (f" Refund recorded: RWF {refund_amount:,.0f}." if refund_amount > 0 else "")
        ),
        url=locked.get_absolute_url(),
    )
    notify(
        locked.provider.user,
        kind="booking_cancelled",
        title=f"Seat reservation cancelled: {locked.reference}",
        body=f"{locked.customer.full_name} cancelled {locked.passenger_count} seat(s) on {trip.route.name}.",
        url=reverse("shared_transport:provider_manifest", args=[trip.pk]),
    )
    return locked


@transaction.atomic
def complete_trip_bookings(trip: TransportTrip, actor, note: str = "") -> int:
    """Mark confirmed bookings of an arrived trip as completed."""
    if trip.status != Status.ARRIVED:
        raise TripError("Mark the trip as arrived first.")
    bookings = PassengerBooking.objects.filter(trip=trip, status=BookingStatus.CONFIRMED)
    count = 0
    from apps.notifications.services import notify

    for booking in bookings.select_related("customer"):
        booking.status = BookingStatus.COMPLETED
        booking.completed_at = timezone.now()
        booking.save(update_fields=["status", "completed_at", "updated_at"])
        notify(
            booking.customer,
            kind="booking",
            title=f"Trip completed: {booking.reference}",
            body=f"Thank you for travelling with {trip.provider.display_name}. Leave a review to help other passengers.",
            url=booking.get_absolute_url(),
        )
        count += 1
    return count


# --------------------------------------------------------------------------- #
# Check-in and reminders
# --------------------------------------------------------------------------- #
@transaction.atomic
def check_in_ticket(ticket: BookingTicket, actor, notes: str = "") -> PassengerCheckIn:
    ticket = BookingTicket.objects.select_for_update().select_related("booking__trip__provider").get(pk=ticket.pk)
    if actor.pk != ticket.booking.provider.user_id and not actor.is_platform_admin:
        raise TripError("Only the provider can check in passengers for this trip.")
    if hasattr(ticket, "check_in"):
        raise TripError("This ticket was already checked in.")
    if ticket.booking.status != BookingStatus.CONFIRMED:
        raise TripError("This ticket is not valid for boarding.")
    if ticket.booking.trip.status == Status.CANCELLED:
        raise TripError("This trip was cancelled.")
    if ticket.booking.trip.status == Status.ARRIVED:
        raise TripError("This trip already arrived.")
    now = timezone.now()
    ticket.checked_in_at = now
    ticket.save(update_fields=["checked_in_at"])
    check_in = PassengerCheckIn.objects.create(
        ticket=ticket, checked_in_by=actor, passengers_checked_in=ticket.booking.passenger_count, notes=notes[:255]
    )
    log_audit(actor, "ticket.checked_in", target=ticket, description=ticket.ticket_number)
    return check_in


def send_upcoming_trip_reminders(hours: int = 24) -> int:
    """Notify customers about confirmed trips departing within `hours`."""
    from apps.notifications.models import Notification

    now = timezone.now()
    window_end = now + timedelta(hours=hours)
    bookings = PassengerBooking.objects.filter(
        status=BookingStatus.CONFIRMED, trip__departure_time__gte=now, trip__departure_time__lte=window_end
    ).select_related("customer", "trip__route")
    sent = 0
    from apps.notifications.services import notify

    for booking in bookings:
        url = booking.get_absolute_url()
        already = Notification.objects.filter(
            user=booking.customer, kind=Notification.Kind.TRIP_REMINDER, url=url, created_at__gte=now - timedelta(hours=hours + 1)
        ).exists()
        if already:
            continue
        trip = booking.trip
        notify(
            booking.customer,
            kind="trip_reminder",
            title=f"Upcoming trip: {trip.route.name}",
            body=(
                f"Your trip {booking.reference} departs on {timezone.localtime(trip.departure_time):%d %b %Y at %H:%M} "
                f"from {trip.pickup_location or trip.route.origin.name}. Seat(s): {', '.join(str(n) for n in booking.seat_numbers)}."
            ),
            url=url,
        )
        sent += 1
    return sent


# --------------------------------------------------------------------------- #
# Recurring schedules
# --------------------------------------------------------------------------- #
@transaction.atomic
def generate_trips_from_schedule(schedule: RecurringTripSchedule, actor=None, days_ahead: int = 7):
    """Create scheduled trips for matching weekdays from a recurring template."""
    today = timezone.localdate()
    start = schedule.last_generated_date + timedelta(days=1) if schedule.last_generated_date else today
    if schedule.start_date and start < schedule.start_date:
        start = schedule.start_date
    if start < today:
        start = today
    limit = today + timedelta(days=days_ahead)
    if schedule.end_date and limit > schedule.end_date:
        limit = schedule.end_date
    tz = timezone.get_current_timezone()
    created = []
    day = start
    while day <= limit:
        if day.weekday() in (schedule.weekdays or []):
            naive = datetime.combine(day, schedule.departure_time)
            departure = timezone.make_aware(naive, tz)
            deadline = departure - timedelta(minutes=schedule.booking_deadline_minutes)
            if departure > timezone.now() and deadline > timezone.now():
                # Avoid duplicates if the schedule is regenerated.
                exists = TransportTrip.objects.filter(
                    provider=schedule.provider, route=schedule.route, departure_time=departure, is_recurring_generated=True
                ).exists()
                if not exists:
                    try:
                        trip = create_trip(
                            provider=schedule.provider,
                            route=schedule.route,
                            departure_time=departure,
                            total_seats=schedule.total_seats,
                            fare=schedule.fare,
                            vehicle=schedule.vehicle,
                            driver=schedule.driver,
                            booking_deadline=deadline,
                            pickup_location=schedule.pickup_location,
                            actor=actor,
                            is_recurring_generated=True,
                            notes=f"Generated from recurring schedule #{schedule.pk}",
                        )
                        created.append(trip)
                    except TripError:
                        continue
        day += timedelta(days=1)
    schedule.last_generated_date = limit
    schedule.save(update_fields=["last_generated_date", "updated_at"])
    return created
