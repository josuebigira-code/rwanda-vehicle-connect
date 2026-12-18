"""Subscription lifecycle services.

Free plans activate immediately. Paid plans create a pending subscription and
a payment; the subscription activates only after a verified payment success.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.core.services import get_int_setting, log_audit
from .models import ProviderSubscription, SubscriptionPlan

Status = ProviderSubscription.Status


def get_free_plan():
    return SubscriptionPlan.objects.filter(is_active=True, price=0).order_by("sort_order").first()


def get_active_subscription(provider):
    today = timezone.localdate()
    return (
        ProviderSubscription.objects.filter(provider=provider, status=Status.ACTIVE, end_date__gte=today)
        .select_related("plan")
        .order_by("-end_date")
        .first()
    )


def effective_plan(provider):
    subscription = get_active_subscription(provider)
    if subscription:
        return subscription.plan
    return get_free_plan()


def vehicle_limit_for(provider):
    """Maximum number of non-archived vehicles allowed. None = unlimited."""
    plan = effective_plan(provider)
    if plan is None:
        return get_int_setting("subscription.free_max_vehicles", 2)
    return plan.max_vehicles


def vehicle_usage_for(provider) -> int:
    return provider.vehicles.exclude(status="archived").count()


def can_add_vehicle(provider) -> bool:
    limit = vehicle_limit_for(provider)
    if limit is None:
        return True
    return vehicle_usage_for(provider) < limit


def trip_quota_for(provider):
    plan = effective_plan(provider)
    return None if plan is None else plan.max_trips_per_month


def trips_used_this_month(provider) -> int:
    now = timezone.now()
    return provider.trips.filter(created_at__year=now.year, created_at__month=now.month).count()


def can_publish_trip(provider) -> bool:
    quota = trip_quota_for(provider)
    if quota is None:
        return True
    return trips_used_this_month(provider) < quota


@transaction.atomic
def activate_subscription(subscription: ProviderSubscription, payment=None) -> ProviderSubscription:
    today = timezone.localdate()
    # Close any other active subscription for this provider.
    ProviderSubscription.objects.filter(provider=subscription.provider, status=Status.ACTIVE).exclude(
        pk=subscription.pk
    ).update(status=Status.CANCELLED, cancelled_at=timezone.now())
    subscription.status = Status.ACTIVE
    subscription.start_date = today
    subscription.end_date = today + timedelta(days=subscription.plan.duration_days)
    if payment is not None:
        subscription.payment = payment
        subscription.amount_paid = payment.amount
    subscription.save(update_fields=["status", "start_date", "end_date", "payment", "amount_paid", "updated_at"])

    from apps.notifications.services import notify

    notify(
        subscription.provider.user,
        kind="subscription",
        title=f"{subscription.plan.name} plan is active",
        body=f"Your plan is active until {subscription.end_date:%d %B %Y}.",
        url="/dashboard/provider/subscription/",
    )
    return subscription


@transaction.atomic
def start_subscription(provider, plan: SubscriptionPlan, user, method="mtn_momo"):
    """Start a free plan immediately or create a pending paid subscription + payment."""
    if not plan.is_active:
        raise ValueError("This plan is not available.")
    if plan.is_free:
        subscription = ProviderSubscription.objects.create(
            provider=provider, plan=plan, status=Status.PENDING_PAYMENT, amount_paid=0, created_by=user
        )
        return activate_subscription(subscription), None

    subscription = ProviderSubscription.objects.create(
        provider=provider, plan=plan, status=Status.PENDING_PAYMENT, amount_paid=0, created_by=user
    )
    from apps.payments.services import create_subscription_payment

    payment = create_subscription_payment(subscription, method=method)
    return subscription, payment


def activate_subscription_from_payment(payment):
    """Payment success hook for subscription payments."""
    subscription = ProviderSubscription.objects.filter(payment=payment).first()
    if subscription is None:
        # Payment was created before the link was stored; look for the pending subscription.
        subscription = (
            ProviderSubscription.objects.filter(
                provider=payment.provider, status=Status.PENDING_PAYMENT, plan__price=payment.amount, payment__isnull=True
            )
            .order_by("-created_at")
            .first()
        )
    if subscription is None:
        return None
    if subscription.status == Status.ACTIVE:
        return subscription
    return activate_subscription(subscription, payment=payment)


def cancel_subscription(subscription: ProviderSubscription, actor=None):
    if subscription.status != Status.ACTIVE:
        raise ValueError("Only active subscriptions can be cancelled.")
    subscription.status = Status.CANCELLED
    subscription.cancelled_at = timezone.now()
    subscription.save(update_fields=["status", "cancelled_at", "updated_at"])
    log_audit(actor, "subscription.cancelled", target=subscription, description=subscription.plan.name)
    return subscription


def expire_due_subscriptions() -> int:
    """Mark subscriptions past their end date as expired and notify providers."""
    today = timezone.localdate()
    due = ProviderSubscription.objects.filter(status=Status.ACTIVE, end_date__lt=today).select_related("provider__user", "plan")
    count = 0
    from apps.notifications.services import notify

    for subscription in due:
        subscription.status = Status.EXPIRED
        subscription.save(update_fields=["status", "updated_at"])
        notify(
            subscription.provider.user,
            kind="subscription",
            title=f"Your {subscription.plan.name} plan expired",
            body="Renew your plan to keep its benefits. Free plan limits apply until you renew.",
            url="/dashboard/provider/subscription/",
        )
        count += 1
    return count


def plan_price_decimal(plan: SubscriptionPlan) -> Decimal:
    return Decimal(plan.price)
