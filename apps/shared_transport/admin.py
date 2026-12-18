from django.contrib import admin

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


class RouteStopInline(admin.TabularInline):
    model = RouteStop
    extra = 0


@admin.register(TransportRoute)
class TransportRouteAdmin(admin.ModelAdmin):
    list_display = ("__str__", "distance_km", "estimated_minutes", "is_active")
    list_filter = ("is_active",)
    search_fields = ("origin__name", "destination__name")
    inlines = [RouteStopInline]


class TripStopInline(admin.TabularInline):
    model = TripStop
    extra = 0


class TripStatusHistoryInline(admin.TabularInline):
    model = TripStatusHistory
    extra = 0
    readonly_fields = ("from_status", "to_status", "changed_by", "note", "created_at")


@admin.register(TransportTrip)
class TransportTripAdmin(admin.ModelAdmin):
    list_display = ("route", "provider", "departure_time", "total_seats", "fare", "status")
    list_filter = ("status", "route")
    search_fields = ("route__origin__name", "route__destination__name", "provider__business_name")
    date_hierarchy = "departure_time"
    inlines = [TripStopInline, TripStatusHistoryInline]


class SeatReservationInline(admin.TabularInline):
    model = SeatReservation
    extra = 0


@admin.register(PassengerBooking)
class PassengerBookingAdmin(admin.ModelAdmin):
    list_display = ("reference", "trip", "customer", "passenger_count", "total_fare", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("reference", "customer__email")
    inlines = [SeatReservationInline]


@admin.register(TripSeat)
class TripSeatAdmin(admin.ModelAdmin):
    list_display = ("trip", "seat_number", "status")
    list_filter = ("status",)


@admin.register(BookingTicket)
class BookingTicketAdmin(admin.ModelAdmin):
    list_display = ("ticket_number", "booking", "issued_at", "checked_in_at")
    search_fields = ("ticket_number", "booking__reference")


@admin.register(SeatReservation)
class SeatReservationAdmin(admin.ModelAdmin):
    list_display = ("trip", "seat_number", "booking", "status", "held_until")
    list_filter = ("status",)


@admin.register(RecurringTripSchedule)
class RecurringTripScheduleAdmin(admin.ModelAdmin):
    list_display = ("provider", "route", "departure_time", "is_active", "last_generated_date")
    list_filter = ("is_active",)


@admin.register(PassengerCheckIn)
class PassengerCheckInAdmin(admin.ModelAdmin):
    list_display = ("ticket", "checked_in_by", "passengers_checked_in", "created_at")
