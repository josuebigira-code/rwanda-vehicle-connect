from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.services import get_commission_rate
from apps.core.testing import (
    make_admin,
    make_customer,
    make_district,
    make_place,
    make_provider,
    make_vehicle,
)
from apps.payments.models import Commission, Payment
from apps.rentals.models import RentalBooking
from apps.rentals.services import (
    BookingError,
    approve_rental_booking,
    cancel_rental_booking,
    create_rental_booking,
    quote_rental,
    reject_rental_booking,
)

Status = RentalBooking.Status


@override_settings(DEBUG=True)
class RentalTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.place = make_place("Remera", district)
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()
        cls.other_customer = make_customer("second@example.com", "Second Customer", "0788000003")
        cls.admin = make_admin()
        cls.tomorrow = timezone.localdate() + timedelta(days=1)
        cls.day_after = cls.tomorrow + timedelta(days=1)

    def make_vehicle(self, **kwargs):
        defaults = dict(
            district=self.provider.district,
            place=self.place,
            daily_price=Decimal("100000"),
            weekly_price=None,
            monthly_price=None,
            chauffeur_daily_fee=Decimal("20000"),
        )
        defaults.update(kwargs)
        return make_vehicle(self.provider, **defaults)

    def book(self, vehicle, *, customer=None, start=None, end=None, arrangement="self_drive"):
        return create_rental_booking(
            customer=customer or self.customer,
            vehicle=vehicle,
            start_date=start or self.tomorrow,
            end_date=end or self.day_after,
            arrangement=arrangement,
        )


class PricingTests(RentalTestCase):
    def test_daily_pricing(self):
        vehicle = self.make_vehicle()
        quote = quote_rental(vehicle, self.tomorrow, self.tomorrow + timedelta(days=3))
        self.assertEqual(quote.days, 3)
        self.assertEqual(quote.rental_subtotal, Decimal("300000"))
        self.assertEqual(quote.total_amount, Decimal("300000"))

    def test_weekly_rate_applies_from_seven_days(self):
        vehicle = self.make_vehicle(daily_price=Decimal("50000"), weekly_price=Decimal("300000"))
        quote = quote_rental(vehicle, self.tomorrow, self.tomorrow + timedelta(days=8))
        self.assertEqual(quote.rental_subtotal, Decimal("350000"))  # 1 week + 1 day

    def test_monthly_rate_applies_from_thirty_days(self):
        vehicle = self.make_vehicle(
            daily_price=Decimal("50000"), weekly_price=Decimal("300000"), monthly_price=Decimal("1000000")
        )
        quote = quote_rental(vehicle, self.tomorrow, self.tomorrow + timedelta(days=31))
        self.assertEqual(quote.rental_subtotal, Decimal("1050000"))  # 1 month + 1 day

    def test_chauffeur_fee_is_added(self):
        vehicle = self.make_vehicle()
        quote = quote_rental(vehicle, self.tomorrow, self.tomorrow + timedelta(days=2), arrangement="chauffeur")
        self.assertEqual(quote.chauffeur_fee, Decimal("40000"))
        self.assertEqual(quote.total_amount, Decimal("240000"))

    def test_quote_rejects_bad_date_range(self):
        vehicle = self.make_vehicle()
        with self.assertRaises(BookingError):
            quote_rental(vehicle, self.day_after, self.tomorrow)


class BookingFlowTests(RentalTestCase):
    def test_instant_booking_confirmed_and_commission_is_five_percent(self):
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        self.assertEqual(booking.status, Status.CONFIRMED)
        self.assertEqual(booking.total_amount, Decimal("100000"))
        commission = Commission.objects.get(rental_booking=booking)
        self.assertEqual(commission.booking_amount, Decimal("100000"))
        self.assertEqual(commission.rate_percent, get_commission_rate())
        self.assertEqual(commission.amount, Decimal("5000"))
        self.assertEqual(commission.status, Commission.Status.ACCRUED)

    def test_pricing_snapshot_is_stored(self):
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        snapshot = booking.pricing_snapshot
        self.assertEqual(snapshot.daily_rate, Decimal("100000"))
        self.assertEqual(snapshot.total_amount, Decimal("100000"))
        self.assertEqual(snapshot.commission_amount, Decimal("5000"))

    def test_overlapping_confirmed_booking_is_rejected(self):
        vehicle = self.make_vehicle()
        self.book(vehicle)
        with self.assertRaises(BookingError):
            self.book(vehicle, customer=self.other_customer)
        self.assertEqual(RentalBooking.objects.filter(vehicle=vehicle, status=Status.CONFIRMED).count(), 1)

    def test_adjacent_dates_are_allowed(self):
        vehicle = self.make_vehicle()
        self.book(vehicle)
        second = self.book(vehicle, customer=self.other_customer, start=self.day_after, end=self.day_after + timedelta(days=1))
        self.assertEqual(second.status, Status.CONFIRMED)

    def test_cannot_book_own_vehicle(self):
        vehicle = self.make_vehicle()
        with self.assertRaises(BookingError):
            self.book(vehicle, customer=self.provider.user)

    def test_past_date_is_rejected(self):
        vehicle = self.make_vehicle()
        yesterday = timezone.localdate() - timedelta(days=1)
        with self.assertRaises(BookingError):
            self.book(vehicle, start=yesterday, end=self.tomorrow)

    def test_manual_approval_then_approve(self):
        vehicle = self.make_vehicle(instant_booking=False)
        booking = self.book(vehicle)
        self.assertEqual(booking.status, Status.PENDING_APPROVAL)
        self.assertFalse(Commission.objects.filter(rental_booking=booking).exists())

        payment = approve_rental_booking(booking, self.provider.user, note="Welcome")
        booking.refresh_from_db()
        self.assertEqual(booking.status, Status.CONFIRMED)
        self.assertIsNone(payment)
        self.assertEqual(Commission.objects.get(rental_booking=booking).amount, Decimal("5000"))

    def test_manual_approval_reject(self):
        vehicle = self.make_vehicle(instant_booking=False)
        booking = self.book(vehicle)
        rejected = reject_rental_booking(booking, self.provider.user, "Vehicle in service.")
        self.assertEqual(rejected.status, Status.REJECTED)
        self.assertFalse(Commission.objects.filter(rental_booking=booking).exists())

    def test_only_provider_can_approve(self):
        vehicle = self.make_vehicle(instant_booking=False)
        booking = self.book(vehicle)
        with self.assertRaises(BookingError):
            approve_rental_booking(booking, self.customer)

    def test_customer_can_hold_dates_while_waiting_for_approval(self):
        vehicle = self.make_vehicle(instant_booking=False)
        self.book(vehicle)
        with self.assertRaises(BookingError):
            self.book(vehicle, customer=self.other_customer)

    def test_cancel_confirmed_booking_reverses_commission(self):
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        cancellation = cancel_rental_booking(booking, self.customer, reason="customer_change_of_plan")
        self.assertEqual(cancellation.refund_amount, Decimal("0"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Status.CANCELLED)
        self.assertEqual(Commission.objects.get(rental_booking=booking).status, Commission.Status.REVERSED)

    def test_stranger_cannot_cancel(self):
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        with self.assertRaises(BookingError):
            cancel_rental_booking(booking, self.other_customer)

    def test_cancelled_booking_releases_dates(self):
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        cancel_rental_booking(booking, self.customer)
        again = self.book(vehicle, customer=self.other_customer)
        self.assertEqual(again.status, Status.CONFIRMED)

    def test_payment_policy_full_online_waits_for_verified_payment(self):
        from apps.core.models import PlatformSetting

        PlatformSetting.objects.update_or_create(
            key="rental.payment_policy",
            defaults={"value": "full_online", "value_type": "str", "label": "Rental payment policy"},
        )
        vehicle = self.make_vehicle()
        booking = self.book(vehicle)
        self.assertEqual(booking.status, Status.AWAITING_PAYMENT)
        self.assertFalse(Commission.objects.filter(rental_booking=booking).exists())
        payment = Payment.objects.get(rental_booking=booking)
        self.assertEqual(payment.amount, Decimal("100000"))
        self.assertEqual(payment.status, Payment.Status.PROCESSING)
        # A browser redirect never confirms the booking.
        self.assertEqual(RentalBooking.objects.get(pk=booking.pk).status, Status.AWAITING_PAYMENT)
