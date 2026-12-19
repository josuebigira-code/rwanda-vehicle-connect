from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.testing import make_district, make_provider
from apps.payments.gateways.base import CallbackResult
from apps.payments.models import Payment
from apps.payments.services import apply_payment_result
from .models import ProviderSubscription, SubscriptionPlan
from .services import (
    activate_subscription_from_payment,
    expire_due_subscriptions,
    start_subscription,
)


@override_settings(DEBUG=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SubscriptionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.provider = make_provider(district=district)
        cls.free_plan = SubscriptionPlan.objects.create(
            name="Free", slug="free", price=Decimal("0"), duration_days=30, max_vehicles=2, sort_order=0
        )
        cls.paid_plan = SubscriptionPlan.objects.create(
            name="Premium", slug="premium", price=Decimal("25000"), duration_days=30, max_vehicles=20, sort_order=1
        )

    def test_free_plan_activates_immediately(self):
        subscription, payment = start_subscription(self.provider, self.free_plan, self.provider.user)
        self.assertIsNone(payment)
        self.assertEqual(subscription.status, ProviderSubscription.Status.ACTIVE)
        self.assertEqual(subscription.end_date, timezone.localdate() + timedelta(days=30))

    def test_paid_plan_stays_pending_until_payment_is_verified(self):
        subscription, payment = start_subscription(self.provider, self.paid_plan, self.provider.user)
        self.assertEqual(subscription.status, ProviderSubscription.Status.PENDING_PAYMENT)
        self.assertIsNotNone(payment)
        self.assertEqual(payment.amount, Decimal("25000"))
        self.assertEqual(payment.status, Payment.Status.PENDING)

        apply_payment_result(
            payment,
            result=CallbackResult(
                valid=True,
                event_id="sub-payment-1",
                reference=payment.reference,
                gateway_reference=f"SBX-{payment.reference}",
                status="successful",
                amount=payment.amount,
                verified_with_provider=True,
            ),
            gateway_name="sandbox",
        )
        subscription.refresh_from_db()
        self.assertEqual(subscription.status, ProviderSubscription.Status.ACTIVE)
        self.assertEqual(subscription.amount_paid, Decimal("25000"))

    def test_activate_from_payment_is_idempotent(self):
        subscription, payment = start_subscription(self.provider, self.paid_plan, self.provider.user)
        activate_subscription_from_payment(payment)
        first_end = ProviderSubscription.objects.get(pk=subscription.pk).end_date
        activate_subscription_from_payment(payment)
        subscription.refresh_from_db()
        self.assertEqual(subscription.status, ProviderSubscription.Status.ACTIVE)
        self.assertEqual(subscription.end_date, first_end)

    def test_expire_due_subscriptions_marks_expired_and_notifies(self):
        subscription, _ = start_subscription(self.provider, self.free_plan, self.provider.user)
        ProviderSubscription.objects.filter(pk=subscription.pk).update(
            end_date=timezone.localdate() - timedelta(days=1)
        )
        count = expire_due_subscriptions()
        subscription.refresh_from_db()
        self.assertEqual(count, 1)
        self.assertEqual(subscription.status, ProviderSubscription.Status.EXPIRED)
        self.assertTrue(self.provider.user.notifications.filter(kind="subscription").exists())
