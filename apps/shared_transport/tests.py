from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import (
    make_admin,
    make_customer,
    make_district,
    make_place,
    make_provider,
    make_route,
    make_trip,
    sandbox_callback,
)
from apps.payments.models import Commission, Payment
from apps.shared_transport.models import (
    BookingTicket,
    PassengerBooking,
    SeatReservation,
    TransportTrip,
    TripSeat,
)
from apps.shared_transport.services import (
    TripError,
    cancel_passenger_booking,
    check_in_ticket,
    confirm_passenger_booking,
    hold_seats,
    release_expired_holds,
    update_trip_status,
)

TripStatus = TransportTrip.Status
BookingStatus = PassengerBooking.Status


@override_settings(DEBUG=True)
class TransportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.origin = make_place("Nyabugogo Terminal", district)
        cls.destination = make_place("Musanze Town", make_district("Musanze", "Northern Province", "musanze"))
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()
        cls.other_customer = make_customer("second@example.com", "Second Customer", "0788000003")
        cls.admin = make_admin()
        cls.route = make_route(cls.origin, cls.destination)

    def setUp(self):
        self.trip = make_trip(self.provider, route=self.route, total_seats=14, fare=Decimal("5000"))

    def hold(self, seats, customer=None, trip=None):
        return hold_seats(
            trip=trip or self.trip,
            customer=customer or self.customer,
            seat_numbers=seats,
            contact_phone="0788000001",
        )

    def pay(self, booking):
        payment = booking.pending_payment
        response = sandbox_callback(self.client, payment.reference, amount=payment.amount, event_id=f"evt-{booking.reference}")
        self.assertEqual(response.status_code, 200)
        booking.refresh_from_db()
        return booking


class TripTests(TransportTestCase):
    def test_trip_creates_seats_and_stops(self):
        self.assertEqual(self.trip.seats.count(), 14)
        self.assertEqual(self.trip.stops.count(), 2)
        self.assertEqual(self.trip.status, TripStatus.SCHEDULED)
        self.assertEqual(self.trip.seats_remaining, 14)

    def test_only_verified_provider_can_publish(self):
        pending = make_provider(email="pending@example.com", business_name="Pending Co", phone="0788000077", verified=False)
        with self.assertRaises(TripError):
            make_trip(pending, route=self.route)

    def test_status_workflow_rejects_invalid_transition(self):
        with self.assertRaises(TripError):
            update_trip_status(self.trip, TripStatus.ARRIVED, self.provider.user)
        update_trip_status(self.trip, TripStatus.BOARDING, self.provider.user)
        update_trip_status(self.trip, TripStatus.DEPARTED, self.provider.user, note="On time")
        update_trip_status(self.trip, TripStatus.ARRIVED, self.provider.user)
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.status, TripStatus.ARRIVED)

    def test_cancel_trip_requires_reason(self):
        with self.assertRaises(TripError):
            update_trip_status(self.trip, TripStatus.CANCELLED, self.provider.user, note="")
        update_trip_status(self.trip, TripStatus.CANCELLED, self.provider.user, note="Vehicle breakdown")
        self.trip.refresh_from_db()
        self.assertEqual(self.trip.status, TripStatus.CANCELLED)

    def test_only_owner_or_admin_can_change_status(self):
        with self.assertRaises(TripError):
            update_trip_status(self.trip, TripStatus.BOARDING, self.customer)


class SeatHoldAndPaymentTests(TransportTestCase):
    def test_hold_creates_pending_booking_and_held_seats(self):
        booking = self.hold([1, 2])
        self.assertEqual(booking.status, BookingStatus.PENDING_PAYMENT)
        self.assertEqual(booking.passenger_count, 2)
        self.assertEqual(booking.total_fare, Decimal("10000"))
        self.assertEqual(booking.seat_reservations.filter(status=SeatReservation.Status.HELD).count(), 2)
        self.assertEqual(self.trip.seats.filter(status=TripSeat.Status.HELD).count(), 2)
        payment = booking.pending_payment
        self.assertEqual(payment.status, Payment.Status.PROCESSING)
        self.assertEqual(payment.amount, Decimal("10000"))

    def test_verified_payment_confirms_booking_issues_ticket_and_commission(self):
        booking = self.hold([3, 4])
        self.pay(booking)
        self.assertEqual(booking.status, BookingStatus.CONFIRMED)
        self.assertIsNotNone(booking.confirmed_at)
        ticket = BookingTicket.objects.get(booking=booking)
        self.assertTrue(ticket.ticket_number.startswith("TKT-"))
        self.assertTrue(ticket.qr_payload)
        self.assertEqual(booking.seat_reservations.filter(status=SeatReservation.Status.BOOKED).count(), 2)
        self.assertEqual(self.trip.seats.filter(status=TripSeat.Status.BOOKED, seat_number__in=[3, 4]).count(), 2)
        commission = Commission.objects.get(passenger_booking=booking)
        self.assertEqual(commission.amount, Decimal("500"))

    def test_unsuccessful_payment_returns_are_not_enough(self):
        booking = self.hold([1])
        payment = Payment.objects.get(passenger_booking=booking)
        self.client.force_login(self.customer)
        self.client.get(reverse("payments:return", args=[payment.reference]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.PENDING_PAYMENT)

    def test_invalid_callback_signature_does_not_confirm(self):
        booking = self.hold([1])
        response = self.client.post(
            reverse("payments:callback", args=["sandbox"]),
            data=b'{"reference": "%s", "event_id": "x", "status": "successful"}' % booking.pending_payment.reference.encode(),
            content_type="application/json",
            HTTP_X_SANDBOX_SIGNATURE="bad",
        )
        self.assertEqual(response.status_code, 400)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.PENDING_PAYMENT)

    def test_duplicate_callback_issues_one_ticket_and_one_commission(self):
        booking = self.hold([5])
        payment = booking.pending_payment
        for _ in range(2):
            sandbox_callback(self.client, payment.reference, amount=payment.amount, event_id="same-trip-event")
        self.assertEqual(BookingTicket.objects.filter(booking=booking).count(), 1)
        self.assertEqual(Commission.objects.filter(passenger_booking=booking).count(), 1)

    def test_amount_mismatch_does_not_confirm_and_releases_seats(self):
        booking = self.hold([1])
        payment = booking.pending_payment
        sandbox_callback(self.client, payment.reference, amount=Decimal("1"))
        booking.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertEqual(booking.status, BookingStatus.EXPIRED)
        self.assertEqual(self.trip.seats.get(seat_number=1).status, TripSeat.Status.AVAILABLE)

    def test_declined_payment_releases_seats(self):
        booking = self.hold([6])
        payment = booking.pending_payment
        sandbox_callback(self.client, payment.reference, status="failed", amount=payment.amount)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.EXPIRED)
        self.assertEqual(self.trip.seats.get(seat_number=6).status, TripSeat.Status.AVAILABLE)

    def test_same_seat_cannot_be_booked_by_two_people(self):
        self.hold([7], customer=self.customer)
        with self.assertRaises(TripError):
            self.hold([7], customer=self.other_customer)

    def test_confirmed_seat_cannot_be_booked_again(self):
        booking = self.hold([8])
        self.pay(booking)
        with self.assertRaises(TripError):
            self.hold([8], customer=self.other_customer)

    def test_hold_requires_at_least_one_seat(self):
        with self.assertRaises(TripError):
            self.hold([])

    def test_hold_rejects_owner_booking_own_trip(self):
        with self.assertRaises(TripError):
            self.hold([1], customer=self.provider.user)

    def test_hold_closed_after_booking_deadline(self):
        self.trip.booking_deadline = timezone.now() - timedelta(minutes=5)
        self.trip.save(update_fields=["booking_deadline"])
        with self.assertRaises(TripError) as ctx:
            self.hold([1])
        self.assertIn("closed", str(ctx.exception).lower())

    def test_expired_hold_is_released(self):
        booking = self.hold([9, 10])
        past = timezone.now() - timedelta(minutes=1)
        booking.payment_deadline = past
        booking.save(update_fields=["payment_deadline"])
        booking.seat_reservations.update(held_until=past)
        released = release_expired_holds()
        self.assertGreaterEqual(released, 1)
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingStatus.EXPIRED)
        self.assertEqual(self.trip.seats.filter(status=TripSeat.Status.AVAILABLE, seat_number__in=[9, 10]).count(), 2)

    def test_payment_arriving_after_expiry_is_refunded_automatically(self):
        booking = self.hold([11])
        past = timezone.now() - timedelta(minutes=5)
        booking.payment_deadline = past
        booking.save(update_fields=["payment_deadline"])
        booking.seat_reservations.update(held_until=past)
        release_expired_holds()
        payment = booking.pending_payment
        sandbox_callback(self.client, payment.reference, amount=payment.amount, event_id="late-event")
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.REFUNDED)
        self.assertEqual(payment.refunds.filter(status="completed").count(), 1)

    def test_cancel_confirmed_booking_releases_seats_and_reverses_commission(self):
        booking = self.hold([12])
        self.pay(booking)
        self.trip.departure_time = timezone.now() + timedelta(days=3)
        self.trip.save(update_fields=["departure_time"])
        cancelled = cancel_passenger_booking(booking, self.customer, reason="Plans changed")
        self.assertEqual(cancelled.status, BookingStatus.CANCELLED)
        self.assertEqual(self.trip.seats.get(seat_number=12).status, TripSeat.Status.AVAILABLE)
        self.assertEqual(Commission.objects.get(passenger_booking=booking).status, Commission.Status.REVERSED)
        payment = Payment.objects.get(passenger_booking=booking)
        self.assertEqual(payment.status, Payment.Status.REFUNDED)

    def test_check_in_issues_once_and_only_by_provider(self):
        booking = self.hold([13])
        self.pay(booking)
        ticket = BookingTicket.objects.get(booking=booking)
        with self.assertRaises(TripError):
            check_in_ticket(ticket, self.customer)
        check_in = check_in_ticket(ticket, self.provider.user)
        self.assertEqual(check_in.passengers_checked_in, 1)
        ticket.refresh_from_db()
        self.assertIsNotNone(ticket.checked_in_at)
        with self.assertRaises(TripError):
            check_in_ticket(ticket, self.provider.user)

    def test_manifest_is_private_to_provider(self):
        booking = self.hold([14])
        self.pay(booking)
        url = reverse("shared_transport:provider_manifest", args=[self.trip.pk])
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.provider.user)
        self.assertEqual(self.client.get(url).status_code, 200)
