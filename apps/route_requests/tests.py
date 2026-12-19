from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.core.testing import make_customer, make_district, make_place, make_provider
from .models import RouteRequest, RouteRequestInterest
from .services import (
    RouteRequestError,
    close_route_request,
    create_route_request,
    expire_past_requests,
    express_interest,
)


class RouteRequestServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.origin = make_place("Nyabugogo Terminal", district)
        cls.destination = make_place("Musanze Town", make_district("Musanze", "Northern Province", "musanze"))
        cls.customer = make_customer()
        cls.other_customer = make_customer("other@example.com", "Other User", "0788000008")
        cls.provider = make_provider(email="verified@example.com", phone="0788000003")
        cls.pending_provider = make_provider(
            email="pending@example.com",
            full_name="Pending Provider",
            phone="0788000004",
            verified=False,
        )

    def tomorrow(self):
        return timezone.localdate() + timedelta(days=1)

    def test_create_rejects_same_place_and_past_date(self):
        with self.assertRaises(RouteRequestError):
            create_route_request(
                customer=self.customer,
                origin=self.origin,
                destination=self.origin,
                travel_date=self.tomorrow(),
            )
        with self.assertRaises(RouteRequestError):
            create_route_request(
                customer=self.customer,
                origin=self.origin,
                destination=self.destination,
                travel_date=timezone.localdate() - timedelta(days=1),
            )

    def test_verified_provider_interest_is_recorded_and_notifies_customer(self):
        request = create_route_request(
            customer=self.customer,
            origin=self.origin,
            destination=self.destination,
            travel_date=self.tomorrow(),
            passengers=2,
        )
        interest = express_interest(request, self.provider, "I can depart at 07:00.")
        self.assertEqual(interest.provider_id, self.provider.pk)
        self.assertTrue(RouteRequestInterest.objects.filter(route_request=request, provider=self.provider).exists())
        self.assertEqual(self.customer.notifications.filter(kind="booking").count(), 1)
        # Repeating the interest updates the message without a duplicate record.
        express_interest(request, self.provider, "Departure moved to 08:00.")
        self.assertEqual(request.interests.count(), 1)

    def test_unverified_provider_cannot_express_interest(self):
        request = create_route_request(
            customer=self.customer,
            origin=self.origin,
            destination=self.destination,
            travel_date=self.tomorrow(),
        )
        with self.assertRaises(RouteRequestError):
            express_interest(request, self.pending_provider)

    def test_only_owner_or_admin_can_close_request(self):
        request = create_route_request(
            customer=self.customer,
            origin=self.origin,
            destination=self.destination,
            travel_date=self.tomorrow(),
        )
        with self.assertRaises(RouteRequestError):
            close_route_request(request, self.other_customer)
        close_route_request(request, self.customer)
        request.refresh_from_db()
        self.assertEqual(request.status, RouteRequest.Status.CLOSED)
        with self.assertRaises(RouteRequestError):
            close_route_request(request, self.customer)

    def test_expire_past_requests_marks_open_old_requests_expired(self):
        request = RouteRequest.objects.create(
            customer=self.customer,
            origin=self.origin,
            destination=self.destination,
            travel_date=timezone.localdate() - timedelta(days=1),
        )
        expire_past_requests()
        request.refresh_from_db()
        self.assertEqual(request.status, RouteRequest.Status.EXPIRED)
