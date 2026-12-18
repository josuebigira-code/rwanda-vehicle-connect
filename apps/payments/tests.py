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
    make_vehicle,
    sandbox_callback,
)
from apps.payments.models import Commission, Payment, ProviderSettlement, Refund
from apps.payments.services import (
    accrue_commission,
    apply_payment_result,
    complete_refund_manually,
    create_settlement,
    initiate_payment,
    mark_settlement_paid,
    process_refund,
    request_refund,
)
from apps.rentals.models import RentalBooking
from apps.payments.gateways.sandbox import SandboxGateway
from apps.payments.services import create_payment, process_gateway_callback
from apps.rentals.services import create_rental_booking
import json
import uuid


@override_settings(DEBUG=True)
class PaymentTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.place = make_place("Remera", district)
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()
        cls.admin = make_admin()
        cls.vehicle = make_vehicle(cls.provider, district=district, place=cls.place, daily_price=Decimal("100000"), weekly_price=None, monthly_price=None)

    def make_payment(self, amount=Decimal("10000"), **kwargs):
        payment = create_payment(
            payer=self.customer,
            provider=self.provider,
            amount=amount,
            purpose=Payment.Purpose.BOOKING_PAYMENT,
            method=Payment.Method.MTN_MOMO,
            **kwargs,
        )
        return initiate_payment(payment)

    def test_initiate_uses_sandbox_gateway(self):
        payment = self.make_payment()
        self.assertEqual(payment.gateway, "sandbox")
        self.assertEqual(payment.status, Payment.Status.PROCESSING)
        self.assertIn("/payments/", payment.checkout_url)
        self.assertTrue(payment.gateway_reference.startswith("SBX-"))

    def test_signed_callback_marks_payment_successful(self):
        payment = self.make_payment()
        response = sandbox_callback(self.client, payment.reference, amount=payment.amount)
        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)
        self.assertIsNotNone(payment.paid_at)

    def test_invalid_signature_is_rejected(self):
        payment = self.make_payment()
        body = json.dumps({"reference": payment.reference, "event_id": "e1", "status": "successful"}).encode()
        response = self.client.post(
            reverse("payments:callback", args=["sandbox"]),
            data=body,
            content_type="application/json",
            HTTP_X_SANDBOX_SIGNATURE="deadbeef",
        )
        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PROCESSING)

    def test_unsigned_callback_is_rejected(self):
        payment = self.make_payment()
        body = json.dumps({"reference": payment.reference, "event_id": "e1", "status": "successful"}).encode()
        response = self.client.post(reverse("payments:callback", args=["sandbox"]), data=body, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PROCESSING)

    def test_duplicate_callback_is_idempotent(self):
        payment = self.make_payment()
        sandbox_callback(self.client, payment.reference, amount=payment.amount, event_id="same-event")
        sandbox_callback(self.client, payment.reference, amount=payment.amount, event_id="same-event")
        self.assertEqual(payment.transactions.filter(kind="callback").count(), 1)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)

    def test_amount_mismatch_marks_payment_failed(self):
        payment = self.make_payment(amount=Decimal("10000"))
        sandbox_callback(self.client, payment.reference, amount=Decimal("1"))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertIn("does not match", payment.failure_reason)

    def test_failed_callback_marks_payment_failed(self):
        payment = self.make_payment()
        sandbox_callback(self.client, payment.reference, status="failed", amount=payment.amount)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_return_page_never_marks_payment_paid(self):
        payment = self.make_payment()
        self.client.force_login(self.customer)
        response = self.client.get(reverse("payments:return", args=[payment.reference]))
        self.assertEqual(response.status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PROCESSING)

    def test_other_user_cannot_view_payment(self):
        payment = self.make_payment()
        stranger = make_customer("stranger@example.com", "Stranger", "0788000009")
        self.client.force_login(stranger)
        response = self.client.get(reverse("payments:return", args=[payment.reference]))
        self.assertEqual(response.status_code, 404)

    def test_refund_full_and_partial(self):
        from apps.payments.services import apply_payment_result
        from apps.payments.gateways.base import CallbackResult

        payment = self.make_payment(amount=Decimal("20000"))
        apply_payment_result(
            payment,
            result=CallbackResult(
                valid=True, event_id="pay-1", reference=payment.reference, status="successful", amount=Decimal("20000"), verified_with_provider=True
            ),
            gateway_name="sandbox",
        )
        partial = request_refund(payment, Decimal("5000"), "Partial refund", requested_by=self.admin)
        process_refund(partial, actor=self.admin)
        payment.refresh_from_db()
        self.assertEqual(partial.status, Refund.Status.COMPLETED)
        self.assertEqual(payment.status, Payment.Status.PARTIALLY_REFUNDED)

        rest = request_refund(payment, Decimal("15000"), "Rest of refund", requested_by=self.admin)
        complete_refund_manually(rest, self.admin, note="Paid by bank transfer")
        payment.refresh_from_db()
        self.assertEqual(rest.status, Refund.Status.COMPLETED)
        self.assertEqual(payment.status, Payment.Status.REFUNDED)

    def test_refund_cannot_exceed_payment_amount(self):
        self.make_payment()
        pending = Payment.objects.latest("created_at")
        with self.assertRaises(ValueError):
            request_refund(pending, Decimal("100"), "Not paid yet")


class CommissionAndSettlementTests(PaymentTestCase):
    def pending_booking(self, **extra):
        """A manual-approval booking: created, but not confirmed (no commission yet)."""
        vehicle = make_vehicle(
            self.provider,
            district=self.provider.district,
            place=self.place,
            daily_price=Decimal("100000"),
            weekly_price=None,
            monthly_price=None,
            instant_booking=False,
            registration_number="RAC 500C",
        )
        tomorrow = timezone.localdate() + timedelta(days=1)
        return create_rental_booking(
            customer=self.customer,
            vehicle=vehicle,
            start_date=tomorrow,
            end_date=tomorrow + timedelta(days=1),
            **extra,
        )

    def test_commission_is_five_percent_and_accrued(self):
        booking = self.pending_booking()
        commission = accrue_commission(
            provider=self.provider, booking_amount=booking.total_amount, booking_reference=booking.reference, rental_booking=booking
        )
        self.assertEqual(commission.amount, Decimal("5000"))
        self.assertEqual(commission.status, Commission.Status.ACCRUED)
        self.assertIsNone(commission.settlement)

    def test_commission_is_idempotent(self):
        booking = self.pending_booking()
        accrue_commission(
            provider=self.provider, booking_amount=booking.total_amount, booking_reference=booking.reference, rental_booking=booking
        )
        self.assertIsNone(
            accrue_commission(
                provider=self.provider, booking_amount=booking.total_amount, booking_reference=booking.reference, rental_booking=booking
            )
        )
        self.assertEqual(Commission.objects.filter(booking_reference=booking.reference).count(), 1)

    def test_settlement_marks_commission_settled_only_when_paid(self):
        booking = self.pending_booking()
        commission = accrue_commission(
            provider=self.provider, booking_amount=booking.total_amount, booking_reference=booking.reference, rental_booking=booking
        )
        settlement = create_settlement(self.provider, [commission], self.admin)
        self.assertEqual(settlement.total_commission, Decimal("5000"))
        self.assertEqual(settlement.status, ProviderSettlement.Status.PENDING)
        commission.refresh_from_db()
        self.assertEqual(commission.status, Commission.Status.ACCRUED)

        mark_settlement_paid(settlement, self.admin, amount_received=Decimal("5000"), method="Bank transfer")
        commission.refresh_from_db()
        self.assertEqual(commission.status, Commission.Status.SETTLED)
        self.assertEqual(settlement.status, ProviderSettlement.Status.PAID)


@override_settings(DEBUG=False)
class SandboxDisabledOutsideDebugTests(TestCase):
    def test_sandbox_gateway_is_disabled_when_debug_is_false(self):
        from apps.payments.gateways import GatewayNotConfigured, get_gateway

        with self.assertRaises(GatewayNotConfigured):
            get_gateway("sandbox")
