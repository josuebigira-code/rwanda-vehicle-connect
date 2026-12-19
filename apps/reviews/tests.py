from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.core.testing import make_customer, make_district, make_provider, make_trip, make_vehicle
from apps.rentals.models import RentalBooking
from apps.reviews.models import Review
from apps.reviews.services import (
    ReviewError,
    reply_to_review,
    submit_passenger_review,
    submit_rental_review,
)
from apps.shared_transport.models import PassengerBooking


class ReviewServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()
        cls.other_customer = make_customer("other@example.com", "Other User", "0788000007")
        cls.vehicle = make_vehicle(cls.provider, district=district)

    def make_rental_booking(self, status=RentalBooking.Status.COMPLETED, customer=None):
        today = timezone.localdate()
        return RentalBooking.objects.create(
            reference=f"RENT-{RentalBooking.objects.count() + 1}",
            vehicle=self.vehicle,
            customer=customer or self.customer,
            provider=self.provider,
            start_date=today - timedelta(days=3),
            end_date=today - timedelta(days=1),
            status=status,
            total_amount=Decimal("100000"),
        )

    def test_review_requires_completed_booking(self):
        booking = self.make_rental_booking(status=RentalBooking.Status.CONFIRMED)
        with self.assertRaises(ReviewError):
            submit_rental_review(booking, self.customer, 5)

    def test_only_booking_customer_can_review(self):
        booking = self.make_rental_booking()
        with self.assertRaises(ReviewError):
            submit_rental_review(booking, self.other_customer, 5)

    def test_rental_review_updates_provider_and_vehicle_ratings(self):
        booking = self.make_rental_booking()
        review = submit_rental_review(booking, self.customer, 4, title="Good car", comment="Clean and reliable.")
        self.assertEqual(review.rating, 4)
        self.provider.refresh_from_db()
        self.vehicle.refresh_from_db()
        self.assertEqual(self.provider.rating_count, 1)
        self.assertEqual(self.vehicle.rating_count, 1)
        self.assertEqual(str(self.vehicle.rating_average), "4.00")

        with self.assertRaises(ReviewError):
            submit_rental_review(booking, self.customer, 5)

    def test_rating_is_rounded_average_of_published_reviews(self):
        first = self.make_rental_booking()
        second = self.make_rental_booking(customer=self.other_customer)
        submit_rental_review(first, self.customer, 5)
        submit_rental_review(second, self.other_customer, 4)
        self.provider.refresh_from_db()
        self.assertEqual(self.provider.rating_count, 2)
        self.assertEqual(str(self.provider.rating_average), "4.50")

    def test_provider_reply_is_restricted_to_provider(self):
        booking = self.make_rental_booking()
        review = submit_rental_review(booking, self.customer, 5)
        with self.assertRaises(ReviewError):
            reply_to_review(review, self.customer, "Thanks")
        reply_to_review(review, self.provider.user, "Thank you for choosing us.")
        review.refresh_from_db()
        self.assertEqual(review.provider_reply, "Thank you for choosing us.")
        self.assertIsNotNone(review.replied_at)

    def test_passenger_review_requires_completed_trip_booking(self):
        trip = make_trip(self.provider)
        booking = PassengerBooking.objects.create(
            reference="PAX-1",
            trip=trip,
            customer=self.customer,
            provider=self.provider,
            passenger_count=1,
            total_fare=Decimal("5000"),
            status=PassengerBooking.Status.CONFIRMED,
        )
        with self.assertRaises(ReviewError):
            submit_passenger_review(booking, self.customer, 5)
        booking.status = PassengerBooking.Status.COMPLETED
        booking.save(update_fields=["status", "updated_at"])
        review = submit_passenger_review(booking, self.customer, 5, title="On time")
        self.assertEqual(review.provider_id, self.provider.pk)
        self.assertTrue(Review.objects.filter(passenger_booking=booking).exists())
