"""Tests for the Mobile Money gateway adapters and the status refresh job.

Network calls are mocked so these tests run offline.
"""
import copy
import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.conf import settings as django_settings
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.testing import make_customer, make_district, make_provider
from apps.payments.gateways import get_gateway
from apps.payments.gateways.airtel import AirtelGateway
from apps.payments.gateways.base import CallbackResult, RefundResult
from apps.payments.gateways.mtn_momo import MtnMomoGateway
from apps.payments.models import Payment
from apps.payments.services import (
    create_payment,
    initiate_payment,
    process_gateway_callback,
    refresh_pending_payments,
)


def payment_settings(gateway):
    config = copy.deepcopy(django_settings.PAYMENTS)
    config["GATEWAY"] = gateway
    config["MTN_MOMO"].update(
        {
            "BASE_URL": "https://sandbox.momodeveloper.mtn.com",
            "SUBSCRIPTION_KEY": "sub-key",
            "API_USER": "api-user",
            "API_KEY": "api-key",
        }
    )
    config["AIRTEL"].update(
        {
            "BASE_URL": "https://openapi.airtel.africa",
            "CLIENT_ID": "client-id",
            "CLIENT_SECRET": "client-secret",
        }
    )
    return config


@override_settings(DEBUG=True)
class PaymentGatewayAdapterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()

    def make_payment(self, gateway, amount=Decimal("15000")):
        return create_payment(
            payer=self.customer,
            provider=self.provider,
            amount=amount,
            purpose=Payment.Purpose.BOOKING_PAYMENT,
            method=Payment.Method.MTN_MOMO,
            gateway=gateway,
        )

    def test_mtn_initiate_creates_processing_payment(self):
        payment = self.make_payment("mtn_momo")
        with override_settings(PAYMENTS=payment_settings("mtn_momo")):
            with patch.object(MtnMomoGateway, "_get_token", return_value="token"), patch.object(
                MtnMomoGateway, "_http", return_value=(202, {})
            ):
                payment = initiate_payment(payment, "mtn_momo")
        self.assertEqual(payment.gateway, "mtn_momo")
        self.assertEqual(payment.status, Payment.Status.PROCESSING)
        self.assertTrue(payment.gateway_reference)
        self.assertIn("MTN MoMo", payment.instructions)

    def test_mtn_callback_is_only_a_hint_until_status_is_verified(self):
        payment = self.make_payment("mtn_momo")
        Payment.objects.filter(pk=payment.pk).update(status=Payment.Status.PROCESSING, gateway_reference="mtn-ref-1")
        payment.refresh_from_db()
        body = json.dumps({"referenceId": "mtn-ref-1", "status": "SUCCESSFUL"}).encode()

        with override_settings(PAYMENTS=payment_settings("mtn_momo")):
            with patch.object(MtnMomoGateway, "verify_status", return_value=None):
                outcome = process_gateway_callback("mtn_momo", {}, body)
            payment.refresh_from_db()
            self.assertEqual(outcome["status"], "pending_verification")
            self.assertEqual(payment.status, Payment.Status.PROCESSING)

            confirmed = CallbackResult(
                valid=True,
                event_id="mtn-ref-1:SUCCESSFUL",
                reference=payment.reference,
                gateway_reference="mtn-ref-1",
                status="successful",
                amount=payment.amount,
                verified_with_provider=True,
            )
            with patch.object(MtnMomoGateway, "verify_status", return_value=confirmed):
                outcome = process_gateway_callback("mtn_momo", {}, body)
            payment.refresh_from_db()
            self.assertEqual(outcome["status"], Payment.Status.SUCCESSFUL)
            self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)

    def test_airtel_initiate_and_manual_refund_message(self):
        payment = self.make_payment("airtel_money")
        with override_settings(PAYMENTS=payment_settings("airtel_money")):
            with patch.object(AirtelGateway, "_get_token", return_value="token"), patch.object(
                AirtelGateway, "_http", return_value=(201, {"status": "SUCCESS"})
            ):
                payment = initiate_payment(payment, "airtel_money")
        self.assertEqual(payment.status, Payment.Status.PROCESSING)
        gateway = AirtelGateway()
        result = gateway.refund(payment, None)
        self.assertFalse(result.ok)
        self.assertIn("not automated", result.error)

    def test_airtel_status_query_maps_success_and_amount(self):
        payment = self.make_payment("airtel_money")
        Payment.objects.filter(pk=payment.pk).update(gateway_reference="airtel-ref-1")
        payment.refresh_from_db()
        payload = {"data": {"transaction": {"status_code": "TS", "amount": 15000}}}
        with override_settings(PAYMENTS=payment_settings("airtel_money")):
            with patch.object(AirtelGateway, "_get_token", return_value="token"), patch.object(
                AirtelGateway, "_http", return_value=(200, payload)
            ):
                result = AirtelGateway().verify_status(payment)
        self.assertTrue(result.valid)
        self.assertEqual(result.status, "successful")
        self.assertEqual(result.amount, Decimal("15000"))
        self.assertTrue(result.verified_with_provider)

    def test_refresh_pending_payments_confirms_processing_payment(self):
        payment = self.make_payment("mtn_momo")
        Payment.objects.filter(pk=payment.pk).update(
            status=Payment.Status.PROCESSING,
            gateway_reference="mtn-ref-2",
            created_at=timezone.now() - timedelta(minutes=10),
        )
        payment.refresh_from_db()
        confirmed = CallbackResult(
            valid=True,
            event_id="mtn-ref-2:SUCCESSFUL",
            reference=payment.reference,
            gateway_reference="mtn-ref-2",
            status="successful",
            amount=payment.amount,
            verified_with_provider=True,
        )
        with override_settings(PAYMENTS=payment_settings("mtn_momo")):
            with patch.object(MtnMomoGateway, "verify_status", return_value=confirmed):
                changed = refresh_pending_payments(minutes=3)
        payment.refresh_from_db()
        self.assertEqual(changed, 1)
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)

    def test_refresh_ignores_success_without_amount(self):
        payment = self.make_payment("mtn_momo")
        Payment.objects.filter(pk=payment.pk).update(
            status=Payment.Status.PROCESSING,
            gateway_reference="mtn-ref-3",
            created_at=timezone.now() - timedelta(minutes=10),
        )
        payment.refresh_from_db()
        no_amount = CallbackResult(
            valid=True,
            event_id="mtn-ref-3:SUCCESSFUL",
            reference=payment.reference,
            gateway_reference="mtn-ref-3",
            status="successful",
            amount=None,
            verified_with_provider=True,
        )
        with override_settings(PAYMENTS=payment_settings("mtn_momo")):
            with patch.object(MtnMomoGateway, "verify_status", return_value=no_amount):
                changed = refresh_pending_payments(minutes=3)
        payment.refresh_from_db()
        self.assertEqual(changed, 0)
        self.assertEqual(payment.status, Payment.Status.PROCESSING)

    def test_unconfigured_gateway_fails_payment_cleanly(self):
        payment = self.make_payment("mtn_momo")
        config = copy.deepcopy(django_settings.PAYMENTS)
        config["MTN_MOMO"]["API_KEY"] = ""
        with override_settings(PAYMENTS=config):
            with patch.object(MtnMomoGateway, "_http") as mocked:
                payment = initiate_payment(payment, "mtn_momo")
                mocked.assert_not_called()
        self.assertEqual(payment.status, Payment.Status.FAILED)
        self.assertIn("not configured", payment.failure_reason.lower())
