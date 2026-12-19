"""Payment, refund, commission and settlement services.

Design rules:
  * A booking is confirmed only after a gateway callback or status query is
    authenticated (valid signature, or server-to-server confirmation).
  * Callbacks are idempotent: a unique `idempotency_key` per gateway event is
    stored in PaymentTransaction; repeats do nothing.
  * Role changes happen inside database transactions with row locks where the
    database supports them (PostgreSQL). SQLite serialises writes itself.
  * Commissions are recorded as ACCRUED (owed). They become SETTLED only when
    an administrator marks a settlement as paid.
"""
from decimal import Decimal, ROUND_HALF_UP
import logging

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.services import (
    create_reference,
    get_commission_rate,
    get_decimal_setting,
    log_audit,
)
from .gateways import GatewayNotConfigured, get_gateway
from .models import Commission, Payment, PaymentTransaction, ProviderSettlement, Refund

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Payment creation and initiation
# --------------------------------------------------------------------------- #
def _unique_reference(prefix: str, model) -> str:
    for _ in range(20):
        reference = create_reference(prefix)
        if not model.objects.filter(reference=reference).exists():
            return reference
    raise RuntimeError("Could not generate a unique reference.")


def create_payment(
    *,
    payer,
    amount,
    purpose,
    method,
    provider=None,
    rental_booking=None,
    passenger_booking=None,
    gateway="",
    notes="",
) -> Payment:
    amount = Decimal(amount)
    if amount <= 0:
        raise ValueError("The payment amount must be greater than zero.")
    return Payment.objects.create(
        reference=_unique_reference("PAY", Payment),
        payer=payer,
        provider=provider,
        amount=amount,
        purpose=purpose,
        method=method,
        gateway=gateway or "",
        rental_booking=rental_booking,
        passenger_booking=passenger_booking,
        notes=notes,
    )


def create_subscription_payment(subscription, method="mtn_momo") -> Payment:
    """Create and link a payment for a paid subscription plan."""
    from apps.subscriptions.models import ProviderSubscription

    provider = subscription.provider
    payment = create_payment(
        payer=provider.user,
        provider=provider,
        amount=subscription.plan.price,
        purpose=Payment.Purpose.SUBSCRIPTION,
        method=method,
        notes=f"Subscription: {subscription.plan.name}",
    )
    ProviderSubscription.objects.filter(pk=subscription.pk).update(payment=payment)
    subscription.payment = payment
    return payment


def initiate_payment(payment: Payment, gateway_name=None) -> Payment:
    """Ask the gateway to start (or continue) the payment."""
    if payment.status == Payment.Status.SUCCESSFUL:
        return payment
    try:
        gateway = get_gateway(gateway_name or payment.gateway or None)
    except GatewayNotConfigured as exc:
        payment.status = Payment.Status.FAILED
        payment.failure_reason = str(exc)[:255]
        payment.save(update_fields=["status", "failure_reason", "updated_at"])
        return payment

    result = gateway.initiate(payment)
    payment.gateway = gateway.name
    if result.ok:
        payment.status = Payment.Status.PROCESSING
        payment.gateway_reference = (result.gateway_reference or payment.gateway_reference or "")[:120]
        payment.checkout_url = (result.checkout_url or "")[:500]
        payment.instructions = result.instructions or ""
        payment.failure_reason = ""
    else:
        payment.status = Payment.Status.FAILED
        payment.failure_reason = (result.error or "The payment provider rejected the request.")[:255]
    payment.save()
    PaymentTransaction.objects.create(
        payment=payment,
        kind=PaymentTransaction.Kind.INITIATION,
        reference=payment.gateway_reference[:120],
        payload={
            "ok": result.ok,
            "checkout_url": result.checkout_url,
            "error": result.error,
            "instructions": result.instructions,
        },
        note=payment.failure_reason[:255],
    )
    if not result.ok:
        _on_payment_failed(payment)
    return payment


# --------------------------------------------------------------------------- #
# Gateway callbacks (idempotent)
# --------------------------------------------------------------------------- #
def process_gateway_callback(gateway_name: str, headers, body: bytes) -> dict:
    """Verify and apply a gateway callback. Safe to call repeatedly."""
    try:
        gateway = get_gateway(gateway_name)
    except GatewayNotConfigured as exc:
        return {"ok": False, "error": str(exc)}

    result = gateway.verify_callback(headers=headers, body=body)
    if not result.valid:
        log_audit(
            None,
            "payment.callback_invalid",
            description=f"Gateway {gateway_name}: {result.error or 'invalid callback'}"[:300],
        )
        return {"ok": False, "error": "Invalid callback signature or payload."}

    payment = None
    if result.reference:
        payment = Payment.objects.filter(reference=result.reference).first()
    if payment is None and result.gateway_reference:
        payment = Payment.objects.filter(gateway=gateway.name, gateway_reference=result.gateway_reference).first()
    if payment is None:
        log_audit(
            None,
            "payment.callback_unknown_payment",
            description=f"Gateway {gateway_name}: unknown payment {result.reference or result.gateway_reference}"[:300],
        )
        return {"ok": False, "error": "Unknown payment."}

    if not result.verified_with_provider:
        # Callback is only a hint. Confirm with the provider server-to-server.
        confirmed = gateway.verify_status(payment)
        if confirmed is None or not confirmed.valid:
            return {"ok": True, "status": "pending_verification"}
        if confirmed.reference and confirmed.reference != payment.reference:
            logger.warning("Gateway status reference mismatch for %s", payment.reference)
            return {"ok": False, "error": "Reference mismatch."}
        result = confirmed

    return apply_payment_result(payment, result=result, gateway_name=gateway.name)


def apply_payment_result(payment: Payment, *, result, gateway_name: str) -> dict:
    """Apply a verified result to a payment inside one transaction."""
    event_key = result.event_id or f"{result.gateway_reference}:{result.status}"
    idempotency_key = f"{gateway_name}:{event_key}"[:200]
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=payment.pk)
        if PaymentTransaction.objects.filter(idempotency_key=idempotency_key).exists():
            return {"ok": True, "status": locked.status, "duplicate": True}

        transaction_log = PaymentTransaction(
            payment=locked,
            kind=PaymentTransaction.Kind.CALLBACK,
            reference=(event_key or "")[:120],
            idempotency_key=idempotency_key,
            signature_valid=True,
            payload=result.raw if isinstance(result.raw, dict) else {"raw": str(result.raw)},
        )

        if locked.status in (
            Payment.Status.SUCCESSFUL,
            Payment.Status.REFUNDED,
            Payment.Status.PARTIALLY_REFUNDED,
        ):
            transaction_log.note = "Callback after the payment was already finalised."
            transaction_log.save()
            return {"ok": True, "status": locked.status, "duplicate": True}

        transaction_log.save()

        if result.status == "successful":
            if result.amount is not None and Decimal(result.amount) != locked.amount:
                locked.status = Payment.Status.FAILED
                locked.failure_reason = "Amount reported by the payment provider does not match this payment."
                locked.save(update_fields=["status", "failure_reason", "updated_at"])
                _on_payment_failed(locked)
                return {"ok": True, "status": locked.status}
            if result.gateway_reference:
                locked.gateway_reference = result.gateway_reference[:120]
            _mark_successful(locked)
            return {"ok": True, "status": locked.status}

        if result.status == "failed":
            reason = ""
            if isinstance(result.raw, dict):
                reason = str(result.raw.get("reason") or "")
            locked.status = Payment.Status.FAILED
            locked.failure_reason = (reason or "The payment was declined or failed at the provider.")[:255]
            locked.save(update_fields=["status", "failure_reason", "updated_at"])
            _on_payment_failed(locked)
            return {"ok": True, "status": locked.status}

        if locked.status == Payment.Status.PENDING:
            locked.status = Payment.Status.PROCESSING
            locked.save(update_fields=["status", "updated_at"])
        return {"ok": True, "status": locked.status}


def _mark_successful(payment: Payment):
    """Finalise a payment and trigger the matching business action."""
    payment.status = Payment.Status.SUCCESSFUL
    payment.paid_at = timezone.now()
    payment.failure_reason = ""
    payment.save(update_fields=["status", "paid_at", "failure_reason", "gateway_reference", "updated_at"])
    log_audit(
        payment.payer,
        "payment.successful",
        target=payment,
        description=f"{payment.reference}: RWF {payment.amount:,.0f} ({payment.purpose})",
    )

    confirmed = True
    if payment.purpose == Payment.Purpose.SUBSCRIPTION:
        from apps.subscriptions.services import activate_subscription_from_payment

        activate_subscription_from_payment(payment)
    elif payment.passenger_booking_id:
        from apps.shared_transport.services import confirm_passenger_booking

        confirmed = confirm_passenger_booking(payment.passenger_booking, payment=payment)
    elif payment.rental_booking_id:
        from apps.rentals.services import confirm_rental_booking

        confirmed = confirm_rental_booking(payment.rental_booking, payment=payment)

    from apps.notifications.services import notify

    notify(
        payment.payer,
        kind="payment",
        title=f"Payment received: {payment.reference}",
        body=f"Your payment of RWF {payment.amount:,.0f} was confirmed.",
        url=f"/payments/{payment.reference}/return/",
    )

    if not confirmed:
        # Money arrived after the hold/booking expired. Record it and refund automatically.
        try:
            refund = request_refund(
                payment,
                payment.amount,
                "The booking could not be confirmed because it expired or was cancelled.",
                requested_by=None,
            )
            process_refund(refund)
        except Exception:  # pragma: no cover - defensive
            logger.exception("Automatic refund failed for payment %s", payment.reference)


def _on_payment_failed(payment: Payment):
    if payment.passenger_booking_id:
        from apps.shared_transport.services import handle_seat_payment_failed

        handle_seat_payment_failed(payment.passenger_booking)
    elif payment.rental_booking_id:
        from apps.rentals.services import handle_rental_payment_failed

        handle_rental_payment_failed(payment.rental_booking)
    if payment.payer_id:
        from apps.notifications.services import notify

        notify(
            payment.payer,
            kind="payment",
            title=f"Payment failed: {payment.reference}",
            body=payment.failure_reason or "The payment did not complete. You can try again.",
            url=f"/payments/{payment.reference}/return/",
        )


def refresh_pending_payments(minutes: int = 3, max_age_hours: int = 24) -> int:
    """Ask the gateway for the final status of payments still processing.

    Covers the case where a provider callback was lost. Only payments with a
    gateway reference and an older than `minutes` age are checked.
    """
    from datetime import timedelta

    now = timezone.now()
    qs = Payment.objects.filter(
        status=Payment.Status.PROCESSING,
        gateway__in=("mtn_momo", "airtel_money"),
        gateway_reference__gt="",
        created_at__gte=now - timedelta(hours=max_age_hours),
        created_at__lte=now - timedelta(minutes=minutes),
    )
    changed = 0
    for payment in qs.iterator():
        try:
            gateway = get_gateway(payment.gateway)
            result = gateway.verify_status(payment)
        except Exception:
            logger.exception("Could not refresh payment status for %s", payment.reference)
            continue
        if result is None or not result.valid or result.status == "pending":
            continue
        if result.reference and result.reference != payment.reference:
            logger.warning("Gateway status reference mismatch for %s", payment.reference)
            continue
        if result.status == "successful" and result.amount is None:
            # Never mark a payment successful without a confirmed amount.
            continue
        outcome = apply_payment_result(payment, result=result, gateway_name=gateway.name)
        if outcome.get("status") in (Payment.Status.SUCCESSFUL, Payment.Status.FAILED):
            changed += 1
    return changed


# --------------------------------------------------------------------------- #
# Refunds
# --------------------------------------------------------------------------- #
def request_refund(payment: Payment, amount, reason: str, requested_by=None) -> Refund:
    amount = Decimal(amount)
    if amount <= 0:
        raise ValueError("The refund amount must be greater than zero.")
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=payment.pk)
        if not locked.is_successful:
            raise ValueError("Only successful payments can be refunded.")
        if amount > locked.refundable_amount:
            raise ValueError(
                f"The refund exceeds the remaining refundable amount (RWF {locked.refundable_amount:,.0f})."
            )
        refund = Refund.objects.create(
            payment=locked, amount=amount, reason=reason[:255], requested_by=requested_by, status=Refund.Status.PENDING
        )
    log_audit(requested_by, "refund.requested", target=payment, description=f"RWF {amount:,.0f}: {reason}"[:300])
    return refund


def process_refund(refund: Refund, actor=None) -> Refund:
    """Send a pending refund to the gateway (or complete it for the sandbox)."""
    original = refund
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related("payment").get(pk=refund.pk)
        if refund.status == Refund.Status.COMPLETED:
            for _f in ("status", "notes", "processed_by", "processed_at", "gateway_reference"):
                setattr(original, _f, getattr(refund, _f))
            return refund
        payment = refund.payment
        try:
            gateway = get_gateway(payment.gateway or None)
        except GatewayNotConfigured as exc:
            refund.status = Refund.Status.FAILED
            refund.notes = str(exc)[:255]
            refund.save(update_fields=["status", "notes", "updated_at"])
            for _f in ("status", "notes", "processed_by", "processed_at", "gateway_reference"):
                setattr(original, _f, getattr(refund, _f))
            return refund

        result = gateway.refund(payment, refund)
        refund.processed_by = actor
        refund.processed_at = timezone.now()
        if result.ok:
            refund.status = Refund.Status.COMPLETED
            refund.gateway_reference = (result.gateway_reference or "")[:120]
            refund.notes = ""
            refund.save()
            _sync_payment_after_refund(payment)
            PaymentTransaction.objects.create(
                payment=payment,
                kind=PaymentTransaction.Kind.REFUND,
                reference=refund.gateway_reference,
                payload={"refund_id": refund.pk, "amount": str(refund.amount)},
            )
            log_audit(actor, "refund.completed", target=payment, description=f"RWF {refund.amount:,.0f}"[:300])
            if payment.payer_id:
                from apps.notifications.services import notify

                notify(
                    payment.payer,
                    kind="refund",
                    title=f"Refund processed: {payment.reference}",
                    body=f"A refund of RWF {refund.amount:,.0f} was processed for {payment.reference}.",
                    url=f"/payments/{payment.reference}/return/",
                )
        else:
            refund.status = Refund.Status.FAILED
            refund.notes = (result.error or "The gateway rejected the refund.")[:255]
            refund.save()
            log_audit(actor, "refund.failed", target=payment, description=refund.notes[:300])
    for _f in ("status", "notes", "processed_by", "processed_at", "gateway_reference"):
        setattr(original, _f, getattr(refund, _f))
    return refund


def complete_refund_manually(refund: Refund, actor, note: str = "") -> Refund:
    """Mark a refund as completed after processing it outside the platform."""
    original = refund
    with transaction.atomic():
        refund = Refund.objects.select_for_update().select_related("payment").get(pk=refund.pk)
        if refund.status == Refund.Status.COMPLETED:
            for _f in ("status", "notes", "processed_by", "processed_at", "gateway_reference"):
                setattr(original, _f, getattr(refund, _f))
            return refund
        refund.status = Refund.Status.COMPLETED
        refund.processed_by = actor
        refund.processed_at = timezone.now()
        if note:
            refund.notes = note[:255]
        refund.save()
        _sync_payment_after_refund(refund.payment)
        log_audit(actor, "refund.completed_manually", target=refund.payment, description=f"RWF {refund.amount:,.0f}")
    for _f in ("status", "notes", "processed_by", "processed_at", "gateway_reference"):
        setattr(original, _f, getattr(refund, _f))
    return refund


def _sync_payment_after_refund(payment: Payment):
    total = sum(r.amount for r in payment.refunds.filter(status=Refund.Status.COMPLETED))
    payment.status = Payment.Status.REFUNDED if total >= payment.amount else Payment.Status.PARTIALLY_REFUNDED
    payment.save(update_fields=["status", "updated_at"])


# --------------------------------------------------------------------------- #
# Commission
# --------------------------------------------------------------------------- #
def accrue_commission(
    *,
    provider,
    booking_amount,
    booking_reference: str,
    rental_booking=None,
    passenger_booking=None,
) -> Commission | None:
    """Record commission owed on a confirmed booking. Idempotent."""
    rate = get_commission_rate()
    booking_amount = Decimal(booking_amount)
    amount = (booking_amount * rate / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    if rate <= 0 or amount <= 0:
        return None
    try:
        with transaction.atomic():
            commission, created = Commission.objects.get_or_create(
                rental_booking=rental_booking,
                passenger_booking=passenger_booking,
                defaults={
                    "provider": provider,
                    "booking_reference": booking_reference,
                    "booking_amount": booking_amount,
                    "rate_percent": rate,
                    "amount": amount,
                    "status": Commission.Status.ACCRUED,
                },
            )
    except IntegrityError:
        return None
    if created:
        log_audit(
            None,
            "commission.accrued",
            target=commission,
            description=f"{booking_reference}: RWF {amount:,.0f} ({rate}% of RWF {booking_amount:,.0f})",
        )
    return commission if created else None


def reverse_booking_commission(*, rental_booking=None, passenger_booking=None) -> int:
    """Reverse ACCRUED commission when a confirmed booking is cancelled."""
    qs = Commission.objects.filter(status=Commission.Status.ACCRUED)
    if rental_booking is not None:
        qs = qs.filter(rental_booking=rental_booking)
    if passenger_booking is not None:
        qs = qs.filter(passenger_booking=passenger_booking)
    return qs.update(status=Commission.Status.REVERSED, notes="Booking cancelled before settlement.")


def waive_commission(commission: Commission, actor, reason: str) -> Commission:
    if commission.status not in (Commission.Status.ACCRUED,):
        raise ValueError("Only accrued commissions can be waived.")
    commission.status = Commission.Status.WAIVED
    commission.notes = reason[:255]
    commission.save(update_fields=["status", "notes", "updated_at"])
    log_audit(actor, "commission.waived", target=commission, description=reason[:300])
    return commission


def commission_owed_total(provider) -> Decimal:
    from django.db.models import Sum

    return (
        provider.commissions.filter(status=Commission.Status.ACCRUED).aggregate(total=Sum("amount"))["total"]
        or Decimal("0")
    )


# --------------------------------------------------------------------------- #
# Provider settlements
# --------------------------------------------------------------------------- #
@transaction.atomic
def create_settlement(provider, commissions, actor, notes: str = "") -> ProviderSettlement:
    commissions = list(commissions)
    if not commissions:
        raise ValueError("Select at least one commission to settle.")
    for commission in commissions:
        if commission.provider_id != provider.pk:
            raise ValueError("All commissions in a settlement must belong to the same provider.")
        if commission.status != Commission.Status.ACCRUED:
            raise ValueError("Only accrued (unsettled) commissions can be added to a settlement.")
        if commission.settlement_id and commission.settlement.status == ProviderSettlement.Status.PENDING:
            raise ValueError("A commission is already part of a pending settlement.")
    total = sum((c.amount for c in commissions), Decimal("0"))
    period_start = min(c.created_at.date() for c in commissions)
    period_end = max(c.created_at.date() for c in commissions)
    settlement = ProviderSettlement.objects.create(
        provider=provider,
        reference=_unique_reference("SET", ProviderSettlement),
        period_start=period_start,
        period_end=period_end,
        total_commission=total,
        recorded_by=actor,
        notes=notes,
    )
    Commission.objects.filter(pk__in=[c.pk for c in commissions]).update(settlement=settlement)
    log_audit(actor, "settlement.created", target=settlement, description=f"{provider.display_name}: RWF {total:,.0f}")
    return settlement


@transaction.atomic
def mark_settlement_paid(settlement: ProviderSettlement, actor, amount_received=None, method: str = "", notes: str = ""):
    original = settlement
    settlement = ProviderSettlement.objects.select_for_update().select_related("provider__user").get(pk=settlement.pk)
    if settlement.status == ProviderSettlement.Status.PAID:
        for _f in ("status", "paid_at", "amount_received", "method", "notes", "recorded_by"):
            setattr(original, _f, getattr(settlement, _f))
        return settlement
    if settlement.status == ProviderSettlement.Status.VOID:
        raise ValueError("A void settlement cannot be marked as paid.")
    settlement.status = ProviderSettlement.Status.PAID
    settlement.paid_at = timezone.now()
    settlement.amount_received = (
        Decimal(amount_received) if amount_received is not None else settlement.total_commission
    )
    settlement.method = method[:60]
    if notes:
        settlement.notes = notes
    settlement.recorded_by = actor
    settlement.save()
    settlement.commissions.filter(status=Commission.Status.ACCRUED).update(status=Commission.Status.SETTLED)
    log_audit(
        actor,
        "settlement.paid",
        target=settlement,
        description=f"{settlement.provider.display_name}: RWF {settlement.amount_received:,.0f}",
    )
    from apps.notifications.services import notify

    notify(
        settlement.provider.user,
        kind="payment",
        title=f"Commission settlement {settlement.reference} marked as paid",
        body=(
            f"We recorded your settlement of RWF {settlement.amount_received:,.0f} "
            f"for the period {settlement.period_start:%d %b %Y} - {settlement.period_end:%d %b %Y}."
        ),
        url="/dashboard/provider/finance/",
    )
    for _f in ("status", "paid_at", "amount_received", "method", "notes", "recorded_by"):
        setattr(original, _f, getattr(settlement, _f))
    return settlement


@transaction.atomic
def void_settlement(settlement: ProviderSettlement, actor, reason: str = ""):
    settlement = ProviderSettlement.objects.select_for_update().get(pk=settlement.pk)
    if settlement.status == ProviderSettlement.Status.PAID:
        raise ValueError("Paid settlements cannot be voided.")
    settlement.status = ProviderSettlement.Status.VOID
    if reason:
        settlement.notes = reason[:500]
    settlement.save()
    settlement.commissions.filter(status=Commission.Status.ACCRUED).update(settlement=None)
    log_audit(actor, "settlement.voided", target=settlement, description=reason[:300])
    return settlement
