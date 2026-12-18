"""Shared passenger transport: routes, scheduled trips, seats, bookings and tickets.

Seat model:
  TransportTrip --< TripSeat               one row per physical seat
  PassengerBooking --< SeatReservation     holds seats for one customer
A seat number can have only one active (held/booked) reservation at a time,
enforced by a partial unique constraint. Segment fields (`from_stop_order`,
`to_stop_order`) prepare for intermediate-stop reservations.
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone


class TransportRoute(models.Model):
    origin = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="routes_from")
    destination = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="routes_to")
    distance_km = models.DecimalField(max_digits=6, decimal_places=1, null=True, blank=True)
    estimated_minutes = models.PositiveIntegerField(null=True, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["origin__name", "destination__name"]
        constraints = [
            models.UniqueConstraint(fields=["origin", "destination"], name="uniq_route_origin_destination"),
            models.CheckConstraint(condition=~Q(origin=models.F("destination")), name="route_origin_differs_destination"),
        ]

    def __str__(self):
        return self.name

    @property
    def name(self):
        return f"{self.origin.name} → {self.destination.name}"


class RouteStop(models.Model):
    route = models.ForeignKey(TransportRoute, on_delete=models.CASCADE, related_name="stops")
    place = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="route_stops")
    stop_order = models.PositiveSmallIntegerField()
    minutes_from_origin = models.PositiveIntegerField(null=True, blank=True)
    is_pickup_allowed = models.BooleanField(default=True)
    is_dropoff_allowed = models.BooleanField(default=True)

    class Meta:
        ordering = ["stop_order"]
        constraints = [
            models.UniqueConstraint(fields=["route", "stop_order"], name="uniq_stop_order_per_route"),
            models.UniqueConstraint(fields=["route", "place"], name="uniq_place_per_route"),
        ]

    def __str__(self):
        return f"{self.route.name} stop {self.stop_order}: {self.place.name}"


class TransportTripQuerySet(models.QuerySet):
    def bookable(self, now=None):
        now = now or timezone.now()
        return self.filter(
            status__in=[TransportTrip.Status.SCHEDULED, TransportTrip.Status.DELAYED],
            provider__status="verified",
            provider__user__is_active=True,
            booking_deadline__gt=now,
            departure_time__gt=now,
        )

    def upcoming(self, now=None):
        now = now or timezone.now()
        return self.filter(departure_time__gte=now).exclude(status__in=[TransportTrip.Status.CANCELLED, TransportTrip.Status.ARRIVED])


class TransportTrip(models.Model):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        BOARDING = "boarding", "Boarding"
        DEPARTED = "departed", "Departed"
        ARRIVED = "arrived", "Arrived"
        DELAYED = "delayed", "Delayed"
        CANCELLED = "cancelled", "Cancelled"

    BOOKABLE_STATUSES = (Status.SCHEDULED, Status.DELAYED)
    ACTIVE_SEAT_STATUSES = ("held", "booked")

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="trips")
    route = models.ForeignKey(TransportRoute, on_delete=models.PROTECT, related_name="trips")
    vehicle = models.ForeignKey("vehicles.Vehicle", null=True, blank=True, on_delete=models.SET_NULL, related_name="trips")
    driver = models.ForeignKey("providers.Driver", null=True, blank=True, on_delete=models.SET_NULL, related_name="trips")
    departure_time = models.DateTimeField(db_index=True)
    expected_arrival_time = models.DateTimeField(null=True, blank=True)
    total_seats = models.PositiveSmallIntegerField()
    fare = models.DecimalField("fare per seat (RWF)", max_digits=10, decimal_places=0)
    booking_deadline = models.DateTimeField(help_text="Seats cannot be booked after this time.")
    pickup_location = models.CharField(max_length=255, blank=True)
    pickup_place = models.ForeignKey(
        "locations.Place", null=True, blank=True, on_delete=models.SET_NULL, related_name="trip_pickups"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED, db_index=True)
    delay_minutes = models.PositiveSmallIntegerField(default=0)
    status_note = models.CharField(max_length=255, blank=True)
    cancellation_reason = models.CharField(max_length=255, blank=True)
    is_recurring_generated = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="trips_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TransportTripQuerySet.as_manager()

    class Meta:
        ordering = ["departure_time"]
        indexes = [
            models.Index(fields=["route", "departure_time"]),
            models.Index(fields=["provider", "departure_time"]),
            models.Index(fields=["status", "departure_time"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(fare__gt=0), name="trip_fare_positive"),
            models.CheckConstraint(condition=Q(total_seats__gt=0), name="trip_total_seats_positive"),
        ]

    def __str__(self):
        return f"{self.route.name} - {self.departure_time:%d %b %Y %H:%M}"

    def get_absolute_url(self):
        return reverse("shared_transport:trip_detail", args=[self.pk])

    @property
    def effective_arrival_time(self):
        if self.expected_arrival_time:
            return self.expected_arrival_time + timezone.timedelta(minutes=self.delay_minutes or 0)
        return None

    @property
    def seats_taken(self) -> int:
        return self.seats.filter(status__in=("held", "booked")).count()

    @property
    def seats_remaining(self) -> int:
        return max(self.total_seats - self.seats_taken, 0)

    @property
    def is_bookable(self) -> bool:
        return bool(
            self.status in self.BOOKABLE_STATUSES
            and self.provider.is_verified
            and self.booking_deadline > timezone.now()
            and self.departure_time > timezone.now()
            and self.seats_remaining > 0
        )

    @property
    def is_departed(self) -> bool:
        return self.status in (self.Status.DEPARTED, self.Status.ARRIVED)


class TripStop(models.Model):
    trip = models.ForeignKey(TransportTrip, on_delete=models.CASCADE, related_name="stops")
    place = models.ForeignKey("locations.Place", on_delete=models.PROTECT, related_name="trip_stops")
    stop_order = models.PositiveSmallIntegerField()
    scheduled_time = models.DateTimeField(null=True, blank=True)
    fare_from_origin = models.DecimalField(max_digits=10, decimal_places=0, null=True, blank=True)

    class Meta:
        ordering = ["stop_order"]
        constraints = [models.UniqueConstraint(fields=["trip", "stop_order"], name="uniq_stop_order_per_trip")]

    def __str__(self):
        return f"{self.trip_id} stop {self.stop_order}: {self.place.name}"


class TripSeat(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        HELD = "held", "Held"
        BOOKED = "booked", "Booked"
        BLOCKED = "blocked", "Blocked"

    trip = models.ForeignKey(TransportTrip, on_delete=models.CASCADE, related_name="seats")
    seat_number = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=10, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE, db_index=True)

    class Meta:
        ordering = ["seat_number"]
        constraints = [
            models.UniqueConstraint(fields=["trip", "seat_number"], name="uniq_seat_number_per_trip"),
        ]

    def __str__(self):
        return f"{self.trip_id} seat {self.display_label}"

    @property
    def display_label(self):
        return self.label or str(self.seat_number)


class PassengerBooking(models.Model):
    class Status(models.TextChoices):
        PENDING_PAYMENT = "pending_payment", "Awaiting payment"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"
        COMPLETED = "completed", "Completed"
        EXPIRED = "expired", "Expired"

    ACTIVE_STATUSES = (Status.PENDING_PAYMENT, Status.CONFIRMED, Status.COMPLETED)
    CANCELLABLE_STATUSES = (Status.PENDING_PAYMENT, Status.CONFIRMED)

    reference = models.CharField(max_length=24, unique=True)
    trip = models.ForeignKey(TransportTrip, on_delete=models.PROTECT, related_name="bookings")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="passenger_bookings")
    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.PROTECT, related_name="passenger_bookings")
    passenger_count = models.PositiveSmallIntegerField()
    total_fare = models.DecimalField(max_digits=12, decimal_places=0)
    currency = models.CharField(max_length=3, default="RWF")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_PAYMENT, db_index=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    payment_deadline = models.DateTimeField(null=True, blank=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["customer", "status"]),
            models.Index(fields=["trip", "status"]),
            models.Index(fields=["provider", "status"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(passenger_count__gt=0), name="passenger_count_positive"),
            models.CheckConstraint(condition=Q(total_fare__gte=0), name="passenger_total_fare_non_negative"),
        ]

    def __str__(self):
        return f"{self.reference} - {self.trip.route.name} ({self.status})"

    def get_absolute_url(self):
        return reverse("shared_transport:booking_detail", args=[self.reference])

    @property
    def can_cancel(self) -> bool:
        return self.status in self.CANCELLABLE_STATUSES and self.trip.status != TransportTrip.Status.CANCELLED

    @property
    def can_review(self) -> bool:
        return self.status == self.Status.COMPLETED and not hasattr(self, "review")

    @property
    def seat_numbers(self):
        return [r.seat_number for r in self.seat_reservations.filter(status__in=["held", "booked"]).order_by("seat_number")]


class SeatReservation(models.Model):
    """A seat (or route segment) held or booked by one PassengerBooking."""

    class Status(models.TextChoices):
        HELD = "held", "Held (awaiting payment)"
        BOOKED = "booked", "Booked"
        RELEASED = "released", "Released"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    ACTIVE_STATUSES = (Status.HELD, Status.BOOKED)

    booking = models.ForeignKey(PassengerBooking, on_delete=models.CASCADE, related_name="seat_reservations")
    trip = models.ForeignKey(TransportTrip, on_delete=models.CASCADE, related_name="seat_reservations")
    trip_seat = models.ForeignKey(TripSeat, null=True, blank=True, on_delete=models.SET_NULL, related_name="reservations")
    seat_number = models.PositiveSmallIntegerField()
    passenger_name = models.CharField(max_length=120, blank=True)
    # Route segment support: stop order 1..N. Whole-route bookings use 1..N.
    from_stop_order = models.PositiveSmallIntegerField(default=1)
    to_stop_order = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.HELD, db_index=True)
    held_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["seat_number"]
        indexes = [
            models.Index(fields=["trip", "status"]),
            models.Index(fields=["status", "held_until"]),
        ]
        constraints = [
            # One active reservation per seat. Segment overlap is validated in services.
            models.UniqueConstraint(
                fields=["trip", "seat_number"],
                condition=Q(status__in=["held", "booked"]),
                name="uniq_active_seat_per_trip",
            ),
            models.CheckConstraint(condition=Q(to_stop_order__gte=models.F("from_stop_order")), name="reservation_segment_valid"),
        ]

    def __str__(self):
        return f"{self.trip_id} seat {self.seat_number} ({self.status})"


class BookingTicket(models.Model):
    booking = models.OneToOneField(PassengerBooking, on_delete=models.CASCADE, related_name="ticket")
    ticket_number = models.CharField(max_length=24, unique=True)
    qr_payload = models.TextField(help_text="Signed token encoded in the digital ticket.")
    issued_at = models.DateTimeField(default=timezone.now)
    checked_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self):
        return self.ticket_number

    @property
    def is_valid(self) -> bool:
        return (
            self.booking.status == PassengerBooking.Status.CONFIRMED
            and self.booking.trip.status != TransportTrip.Status.CANCELLED
        )


class TripStatusHistory(models.Model):
    trip = models.ForeignKey(TransportTrip, on_delete=models.CASCADE, related_name="status_history")
    from_status = models.CharField(max_length=12, choices=TransportTrip.Status.choices, blank=True)
    to_status = models.CharField(max_length=12, choices=TransportTrip.Status.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="trip_status_changes"
    )
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "trip status histories"

    def __str__(self):
        return f"Trip {self.trip_id}: {self.from_status or 'new'} -> {self.to_status}"


class PassengerCheckIn(models.Model):
    ticket = models.OneToOneField(BookingTicket, on_delete=models.CASCADE, related_name="check_in")
    checked_in_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="ticket_check_ins"
    )
    passengers_checked_in = models.PositiveSmallIntegerField(default=1)
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Check-in for {self.ticket.ticket_number}"


class RecurringTripSchedule(models.Model):
    """Template that generates scheduled trips on selected weekdays."""

    provider = models.ForeignKey("providers.ProviderProfile", on_delete=models.CASCADE, related_name="recurring_schedules")
    route = models.ForeignKey(TransportRoute, on_delete=models.CASCADE, related_name="recurring_schedules")
    vehicle = models.ForeignKey("vehicles.Vehicle", null=True, blank=True, on_delete=models.SET_NULL, related_name="recurring_schedules")
    driver = models.ForeignKey("providers.Driver", null=True, blank=True, on_delete=models.SET_NULL, related_name="recurring_schedules")
    weekdays = models.JSONField(default=list, help_text="Weekdays as numbers: 0=Monday ... 6=Sunday.")
    departure_time = models.TimeField()
    fare = models.DecimalField(max_digits=10, decimal_places=0)
    total_seats = models.PositiveSmallIntegerField()
    booking_deadline_minutes = models.PositiveIntegerField(default=120)
    pickup_location = models.CharField(max_length=255, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    last_generated_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Recurring {self.route.name} by {self.provider.display_name}"
