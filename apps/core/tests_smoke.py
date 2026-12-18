"""Page-render smoke tests and role-based access checks.

Every public, customer, provider and admin page is rendered once with real
database objects (no demo data). A failure here means a template, context key
or URL name is broken.
"""
import os
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core.testing import (
    make_admin,
    make_category,
    make_customer,
    make_district,
    make_place,
    make_provider,
    make_route,
    make_trip,
    make_vehicle,
    sandbox_callback,
)
from apps.dashboard.models import SupportTicket
from apps.locations.models import Place
from apps.payments.models import Commission, Payment, Refund
from apps.payments.services import create_settlement, request_refund
from apps.providers.models import Driver, ProviderCredential
from apps.rentals.models import RentalBooking
from apps.rentals.services import create_rental_booking
from apps.route_requests.models import RouteRequest
from apps.shared_transport.models import PassengerBooking
from apps.shared_transport.services import hold_seats
from apps.subscriptions.models import SubscriptionPlan
from apps.payments.models import ProviderSettlement
from apps.vehicles.models import VehicleDocument


@override_settings(DEBUG=True)
class SmokeTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.district = make_district()
        cls.place = make_place("Remera", cls.district)
        cls.other_place = make_place("Musanze Town", make_district("Musanze", "Northern Province", "musanze"))
        cls.category = make_category()
        cls.plan = SubscriptionPlan.objects.create(
            name="Free", slug="free", price=0, billing_period="monthly", max_vehicles=2, max_trips_per_month=10, duration_days=30, is_active=True
        )
        cls.provider = make_provider(district=cls.district)
        cls.customer = make_customer()
        cls.admin = make_admin()
        cls.vehicle = make_vehicle(
            cls.provider,
            category=cls.category,
            district=cls.district,
            place=cls.place,
            daily_price=Decimal("100000"),
            weekly_price=None,
            monthly_price=None,
        )
        cls.second_vehicle = make_vehicle(
            cls.provider,
            category=cls.category,
            district=cls.district,
            place=cls.place,
            registration_number="RAC 202B",
            title_make="Toyota",
            model="Coaster",
            seats=14,
            arrangement="chauffeur",
        )
        cls.route = make_route(cls.place, cls.other_place)
        cls.trip = make_trip(cls.provider, route=cls.route, total_seats=14, fare=Decimal("5000"))
        cls.driver = Driver.objects.create(
            provider=cls.provider,
            full_name="Jean Driver",
            phone="0788111222",
            licence_number="DL-12345",
            licence_expiry=timezone.localdate() + timedelta(days=365),
        )

        tomorrow = timezone.localdate() + timedelta(days=1)
        cls.rental = create_rental_booking(
            customer=cls.customer,
            vehicle=cls.vehicle,
            start_date=tomorrow,
            end_date=tomorrow + timedelta(days=1),
            arrangement="self_drive",
        )

        cls.passenger_booking = hold_seats(
            trip=cls.trip, customer=cls.customer, seat_numbers=[1, 2], contact_phone="0788000001"
        )
        cls.payment = cls.passenger_booking.pending_payment
        cls.commission = Commission.objects.create(
            provider=cls.provider,
            passenger_booking=cls.passenger_booking,
            booking_reference=cls.passenger_booking.reference,
            booking_amount=cls.passenger_booking.total_fare,
            rate_percent=Decimal("5.00"),
            amount=Decimal("500"),
        )
        cls.settlement = create_settlement(cls.provider, [cls.commission], cls.admin)
        from apps.payments.services import apply_payment_result
        from apps.payments.gateways.base import CallbackResult
        apply_payment_result(
            cls.payment,
            result=CallbackResult(
                valid=True,
                event_id="smoke-confirm",
                reference=cls.payment.reference,
                status="successful",
                amount=cls.payment.amount,
                verified_with_provider=True,
            ),
            gateway_name="sandbox",
        )
        cls.payment.refresh_from_db()
        cls.refund = request_refund(cls.payment, Decimal("1000"), "Smoke test refund", requested_by=cls.admin)
        cls.ticket = SupportTicket.objects.create(
            user=cls.customer, name="Test Customer", email=cls.customer.email, subject="Hello", message="A question", category="general"
        )
        cls.route_request = RouteRequest.objects.create(
            customer=cls.customer,
            origin=cls.place,
            destination=cls.other_place,
            travel_date=timezone.localdate() + timedelta(days=3),
            passengers=2,
        )
        cls.credential = ProviderCredential.objects.create(
            provider=cls.provider,
            credential_type="national_id",
            title="National ID",
            document=SimpleUploadedFile("national-id.pdf", b"%PDF-1.4 smoke test"),
        )
        cls.vehicle_document = VehicleDocument.objects.create(
            vehicle=cls.vehicle,
            doc_type="registration",
            title="Registration certificate",
            file=SimpleUploadedFile("registration.pdf", b"%PDF-1.4 smoke test"),
        )

    def setUp(self):
        from apps.payments.services import apply_payment_result
        from apps.payments.gateways.base import CallbackResult

        booking = PassengerBooking.objects.get(pk=self.passenger_booking.pk)
        if booking.status == PassengerBooking.Status.PENDING_PAYMENT:
            apply_payment_result(
                Payment.objects.get(pk=self.payment.pk),
                result=CallbackResult(
                    valid=True,
                    event_id="smoke-confirm",
                    reference=self.payment.reference,
                    status="successful",
                    amount=self.payment.amount,
                    verified_with_provider=True,
                ),
                gateway_name="sandbox",
            )
        self.passenger_booking.refresh_from_db()
        self.payment.refresh_from_db()

    @classmethod
    def tearDownClass(cls):
        for field_file in (cls.credential.document, cls.vehicle_document.file):
            try:
                field_file.delete(save=False)
            except Exception:
                pass
        super().tearDownClass()

    def assertPages(self, paths, expected=200):
        for path in paths:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, expected, f"{path} returned {response.status_code}")


class PublicPagesTests(SmokeTestBase):
    def test_public_pages_render(self):
        self.assertPages(
            [
                reverse("core:home"),
                reverse("core:how_it_works"),
                reverse("core:about"),
                reverse("core:contact"),
                reverse("core:help_center"),
                reverse("core:terms"),
                reverse("core:privacy"),
                reverse("vehicles:list"),
                reverse("vehicles:detail", args=[self.vehicle.pk]),
                reverse("providers:directory"),
                reverse("providers:detail", args=[self.provider.slug]),
                reverse("providers:reviews", args=[self.provider.slug]),
                reverse("shared_transport:search"),
                reverse("shared_transport:trips"),
                reverse("shared_transport:trip_detail", args=[self.trip.pk]),
                reverse("accounts:login"),
                reverse("accounts:register"),
                reverse("accounts:register_customer"),
                reverse("accounts:register_provider"),
                reverse("accounts:password_reset"),
                reverse("core:health"),
            ]
        )

    def test_vehicle_search_with_filters_renders(self):
        response = self.client.get(reverse("vehicles:list"), {"q": "Toyota", "district": self.district.pk, "category": self.category.pk})
        self.assertEqual(response.status_code, 200)

    def test_trip_search_with_filters_renders(self):
        response = self.client.get(reverse("shared_transport:search"), {"origin": self.place.pk, "destination": self.other_place.pk})
        self.assertEqual(response.status_code, 200)

    def test_htmx_vehicle_results_partial(self):
        response = self.client.get(reverse("vehicles:list"), {"q": "Toyota"}, HTTP_HX_REQUEST="true")
        self.assertIn(response.status_code, (200, 302))

    def test_vehicle_availability_endpoint(self):
        tomorrow = (timezone.localdate() + timedelta(days=5)).isoformat()
        later = (timezone.localdate() + timedelta(days=6)).isoformat()
        response = self.client.get(reverse("vehicles:availability", args=[self.vehicle.pk]), {"start_date": tomorrow, "end_date": later})
        self.assertEqual(response.status_code, 200)


class CustomerPagesTests(SmokeTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.customer)

    def test_customer_pages_render(self):
        self.assertPages(
            [
                reverse("dashboard:customer_home"),
                reverse("dashboard:customer_rentals"),
                reverse("dashboard:customer_trips"),
                reverse("dashboard:customer_tickets"),
                reverse("dashboard:customer_payments"),
                reverse("dashboard:customer_saved"),
                reverse("dashboard:customer_reviews"),
                reverse("dashboard:customer_requests"),
                reverse("notifications:list"),
                reverse("notifications:preferences"),
                reverse("messaging:inbox"),
                reverse("route_requests:create"),
                reverse("route_requests:detail", args=[self.route_request.pk]),
                reverse("rentals:detail", args=[self.rental.reference]),
                reverse("shared_transport:booking_detail", args=[self.passenger_booking.reference]),
                reverse("payments:return", args=[self.payment.reference]),
                reverse("accounts:profile"),
                reverse("accounts:password_change"),
            ]
        )

    def test_customer_cannot_open_provider_or_admin_pages(self):
        self.assertEqual(self.client.get(reverse("dashboard:admin_home")).status_code, 403)
        response = self.client.get(reverse("dashboard:provider_home"))
        self.assertEqual(response.status_code, 302)

    def test_customer_cannot_view_other_users_booking(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("rentals:detail", args=[self.rental.reference])).status_code, 200)
        stranger = make_customer("stranger@example.com", "Stranger", "0788000009")
        self.client.force_login(stranger)
        self.assertEqual(self.client.get(reverse("rentals:detail", args=[self.rental.reference])).status_code, 404)
        self.assertEqual(self.client.get(reverse("shared_transport:booking_detail", args=[self.passenger_booking.reference])).status_code, 404)

    def test_private_documents_are_not_public(self):
        self.assertEqual(self.client.get(reverse("dashboard:provider_credential_file", args=[self.credential.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:provider_vehicle_document_file", args=[self.vehicle_document.pk])).status_code, 404)


class ProviderPagesTests(SmokeTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.provider.user)

    def test_provider_pages_render(self):
        self.assertPages(
            [
                reverse("dashboard:provider_home"),
                reverse("dashboard:provider_vehicles"),
                reverse("dashboard:provider_vehicle_edit", args=[self.vehicle.pk]),
                reverse("dashboard:provider_vehicle_images", args=[self.vehicle.pk]),
                reverse("dashboard:provider_vehicle_documents", args=[self.vehicle.pk]),
                reverse("dashboard:provider_vehicle_availability", args=[self.vehicle.pk]),
                reverse("dashboard:provider_trips"),
                reverse("dashboard:provider_trip_create"),
                reverse("dashboard:provider_trip_edit", args=[self.trip.pk]),
                reverse("dashboard:provider_drivers"),
                reverse("dashboard:provider_driver_edit", args=[self.driver.pk]),
                reverse("dashboard:provider_bookings"),
                reverse("dashboard:provider_reservations"),
                reverse("dashboard:provider_reviews"),
                reverse("dashboard:provider_finance"),
                reverse("dashboard:provider_subscription"),
                reverse("dashboard:provider_verification"),
                reverse("shared_transport:provider_manifest", args=[self.trip.pk]),
                reverse("route_requests:demand"),
                reverse("messaging:inbox"),
                reverse("notifications:list"),
            ]
        )

    def test_provider_cannot_open_admin_pages(self):
        self.assertEqual(self.client.get(reverse("dashboard:admin_home")).status_code, 403)

    def test_provider_can_open_own_private_documents(self):
        response = self.client.get(reverse("dashboard:provider_credential_file", args=[self.credential.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()
        response = self.client.get(reverse("dashboard:provider_vehicle_document_file", args=[self.vehicle_document.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_other_provider_cannot_open_private_documents(self):
        other = make_provider(email="other@example.com", business_name="Other Co", phone="0788000099")
        self.client.force_login(other.user)
        self.assertEqual(self.client.get(reverse("dashboard:provider_credential_file", args=[self.credential.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("dashboard:provider_vehicle_document_file", args=[self.vehicle_document.pk])).status_code, 404)
        response = self.client.get(reverse("dashboard:provider_vehicle_edit", args=[self.vehicle.pk]))
        self.assertEqual(response.status_code, 404)


class AdminPagesTests(SmokeTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def test_admin_pages_render(self):
        self.assertPages(
            [
                reverse("dashboard:admin_home"),
                reverse("dashboard:admin_users"),
                reverse("dashboard:admin_user_detail", args=[self.customer.pk]),
                reverse("dashboard:admin_providers"),
                reverse("dashboard:admin_provider_detail", args=[self.provider.pk]),
                reverse("dashboard:admin_vehicles"),
                reverse("dashboard:admin_rentals"),
                reverse("dashboard:admin_trips"),
                reverse("dashboard:admin_reservations"),
                reverse("dashboard:admin_payments"),
                reverse("dashboard:admin_payment_detail", args=[self.payment.pk]),
                reverse("dashboard:admin_refunds"),
                reverse("dashboard:admin_commissions"),
                reverse("dashboard:admin_settlements"),
                reverse("dashboard:admin_settlement_detail", args=[self.settlement.pk]),
                reverse("dashboard:admin_settings"),
                reverse("dashboard:admin_plans"),
                reverse("dashboard:admin_plan_create"),
                reverse("dashboard:admin_plan_edit", args=[self.plan.pk]),
                reverse("dashboard:admin_categories"),
                reverse("dashboard:admin_category_create"),
                reverse("dashboard:admin_category_edit", args=[self.category.pk]),
                reverse("dashboard:admin_locations"),
                reverse("dashboard:admin_support"),
                reverse("dashboard:admin_support_detail", args=[self.ticket.pk]),
                reverse("dashboard:admin_audit"),
                reverse("vehicles:detail", args=[self.vehicle.pk]),
                reverse("rentals:detail", args=[self.rental.reference]),
                reverse("shared_transport:provider_manifest", args=[self.trip.pk]),
            ]
        )

    def test_admin_can_open_private_documents(self):
        response = self.client.get(reverse("dashboard:provider_credential_file", args=[self.credential.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()
