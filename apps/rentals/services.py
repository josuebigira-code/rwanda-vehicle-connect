"""Rental pricing and booking services.

The booking service is the single place that creates or changes rental
bookings. It uses one database transaction and a row lock on the vehicle so
two overlapping bookings can never both be confirmed.
"""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.services import (
    create_reference,
    get_commission_rate,
    get_decimal_setting,
    get_int_setting,
    get_rental_payment_policy,
    log_audit,
)
from apps.payments.models import Commission, Payment
from apps.vehicles.models import Vehicle
from apps.vehicles.services import check_availability
from .models import (
    RentalBooking,
    RentalBookingStatusHistory,
    RentalCancellation,
    RentalExtension,
    RentalPricingSnapshot,
)

Status = RentalBooking.Status


class BookingError(Exception):
    """Raised when a rental booking cannot be created or changed."""


@dataclass
class RentalQuote:
    days: int
    daily_rate: Decimal
    weekly_rate: Decimal | None
    monthly_rate: Decimal | None
    rental_subtotal: Decimal
    chauffeur_days: int
    chauffeur_daily_fee: Decimal
    chauffeur_fee: Decimal
    deposit_amount: Decimal
    total_amount: Decimal
    commission_rate: Decimal
    commission_amount: Decimal
    breakdown: list
    arrangement: str

    def as_snapshot(self):
        data = asdict(self)
        data.pop("arrangement", None)
        return data


def _money(value) -> Decimal:
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def quote_rental(vehicle: Vehicle, start_date: date, end_date: date, arrangement: str = "self_drive") -> RentalQuote:
    """Calculate the rental price with daily / weekly / monthly rates."""
    if not start_date or not end_date or end_date <= start_date:
        raise BookingError("The return date must be after the pickup date.")
    days = (end_date - start_date).days
    daily = Decimal(vehicle.daily_price)
    weekly = Decimal(vehicle.weekly_price) if vehicle.weekly_price else None
    monthly = Decimal(vehicle.monthly_price) if vehicle.monthly_price else None
    breakdown = []
    subtotal = Decimal("0")

    if days >= 30 and monthly:
        months, remainder = divmod(days, 30)
        subtotal += months * monthly
        breakdown.append({"label": f"{months} month{'s' if months > 1 else ''} × RWF {monthly:,.0f}", "amount": str(months * monthly)})
        if weekly and remainder >= 7:
            weeks, remainder = divmod(remainder, 7)
            subtotal += weeks * weekly
            breakdown.append({"label": f"{weeks} week{'s' if weeks > 1 else ''} × RWF {weekly:,.0f}", "amount": str(weeks * weekly)})
        if remainder:
            subtotal += remainder * daily
            breakdown.append({"label": f"{remainder} day{'s' if remainder > 1 else ''} × RWF {daily:,.0f}", "amount": str(remainder * daily)})
    elif days >= 7 and weekly:
        weeks, remainder = divmod(days, 7)
        subtotal += weeks * weekly
        breakdown.append({"label": f"{weeks} week{'s' if weeks > 1 else ''} × RWF {weekly:,.0f}", "amount": str(weeks * weekly)})
        if remainder:
            subtotal += remainder * daily
            breakdown.append({"label": f"{remainder} day{'s' if remainder > 1 else ''} × RWF {daily:,.0f}", "amount": str(remainder * daily)})
    else:
        subtotal = days * daily
        breakdown.append({"label": f"{days} day{'s' if days > 1 else ''} × RWF {daily:,.0f}", "amount": str(subtotal)})

    chauffeur_fee = Decimal("0")
    chauffeur_days = 0
    if arrangement == RentalBooking.Arrangement.CHAUFFEUR:
        chauffeur_days = days
        chauffeur_fee = days * Decimal(vehicle.chauffeur_daily_fee or 0)
        if chauffeur_fee:
            breakdown.append(
                {"label": f"Chauffeur: {days} day{'s' if days > 1 else ''} × RWF {Decimal(vehicle.chauffeur_daily_fee):,.0f}", "amount": str(chauffeur_fee)}
            )

    total = subtotal + chauffeur_fee
    rate = get_commission_rate()
    commission = _money(total * rate / Decimal("100"))
    return RentalQuote(
        days=days,
        daily_rate=daily,
        weekly_rate=weekly,
        monthly_rate=monthly,
        rental_subtotal=subtotal,
        chauffeur_days=chauffeur_days,
        chauffeur_daily_fee=Decimal(vehicle.chauffeur_daily_fee or 0),
        chauffeur_fee=chauffeur_fee,
        deposit_amount=Decimal(vehicle.deposit_amount or 0),
        total_amount=total,
        commission_rate=rate,
        commission_amount=commission,
        breakdown=breakdown,
        arrangement=arrangement,
    )


def payment_requirement(total_amount: Decimal, policy: str | None = None):
    """Return (policy, amount_due_online) for a new rental."""
    policy = policy or get_rental_payment_policy()
    total_amount = Decimal(total_amount)
    if policy == "deposit":
        percent = get_decimal_setting("rental.deposit_percent", "30")
        percent = min(max(percent, Decimal("0")), Decimal("100"))
        return policy, _money(total_amount * percent / Decimal("100"))
    if policy == "full_online":
        return policy, _money(total_amount)
    return "record_only", Decimal("0")


def _history(booking, to_status, changed_by=None, note="", from_status=None):
    return RentalBookingStatusHistory.objects.create(
        booking=booking, from_status=from_status if from_status is not None else "", to_status=to_status, changed_by=changed_by, note=note[:255]
    )


def _unique_rental_reference() -> str:
    for _ in range(20):
        reference = create_reference("RVC")
        if not RentalBooking.objects.filter(reference=reference).exists():
            return reference
    raise RuntimeError("Could not generate a unique booking reference.")


def _create_booking_payment(booking: RentalBooking, amount: Decimal, method: str) -> Payment:
    from apps.payments.services import create_payment, initiate_payment

    policy = booking.payment_policy
    payment = create_payment(
        payer=booking.customer,
        provider=booking.provider,
        amount=amount,
        purpose=Payment.Purpose.DEPOSIT if policy == "deposit" else Payment.Purpose.BOOKING_PAYMENT,
        method=method,
        rental_booking=booking,
        notes=f"Rental {booking.reference}: {policy}",
    )
    return initiate_payment(payment)


def create_rental_booking(
    *,
    customer,
    vehicle: Vehicle,
    start_date: date,
    end_date: date,
    arrangement: str = RentalBooking.Arrangement.SELF_DRIVE,
    pickup_place=None,
    pickup_address: str = "",
    customer_notes: str = "",
    payment_method: str = Payment.Method.MTN_MOMO,
    request=None,
) -> RentalBooking:
    """Create a rental booking transactionally.

    Instant booking (default): confirmed immediately when the dates are free,
    unless a prepaid policy is active (then it waits for verified payment).
    Providers can disable instant booking; the booking then waits for approval.
    """
    if not customer.is_authenticated:
        raise BookingError("Sign in to book a vehicle.")
    if customer.pk == vehicle.provider.user_id:
        raise BookingError("You cannot book your own vehicle.")
    if arrangement not in RentalBooking.Arrangement.values:
        raise BookingError("Choose self-drive or chauffeur-driven.")
    if arrangement == RentalBooking.Arrangement.SELF_DRIVE and not vehicle.supports_self_drive:
        raise BookingError("This vehicle is offered with a chauffeur only.")
    if arrangement == RentalBooking.Arrangement.CHAUFFEUR and not vehicle.supports_chauffeur:
        raise BookingError("This vehicle is offered for self-drive only.")

    try:
        with transaction.atomic():
            # Row lock prevents two concurrent bookings on the same vehicle (PostgreSQL).
            locked_vehicle = Vehicle.objects.select_for_update().select_related("provider", "provider__user").get(pk=vehicle.pk)
            if not locked_vehicle.is_public:
                raise BookingError("This vehicle is not open for booking.")
            if start_date < timezone.localdate():
                raise BookingError("The pickup date cannot be in the past.")
            available, reason = check_availability(locked_vehicle, start_date, end_date)
            if not available:
                raise BookingError(reason)

            quote = quote_rental(locked_vehicle, start_date, end_date, arrangement)
            policy, due_now = payment_requirement(quote.total_amount)

            instant = bool(locked_vehicle.instant_booking)
            if not instant:
                status = Status.PENDING_APPROVAL
            elif due_now > 0:
                status = Status.AWAITING_PAYMENT
            else:
                status = Status.CONFIRMED

            booking = RentalBooking.objects.create(
                reference=_unique_rental_reference(),
                vehicle=locked_vehicle,
                customer=customer,
                provider=locked_vehicle.provider,
                start_date=start_date,
                end_date=end_date,
                arrangement=arrangement,
                pickup_place=pickup_place,
                pickup_address=pickup_address.strip(),
                customer_notes=customer_notes.strip(),
                status=status,
                instant_booking=instant,
                payment_policy=policy,
                total_amount=quote.total_amount,
                deposit_amount=quote.deposit_amount,
                confirmed_at=timezone.now() if status == Status.CONFIRMED else None,
                payment_due_at=timezone.now() + timezone.timedelta(minutes=30) if status == Status.AWAITING_PAYMENT else None,
            )
            snapshot = quote.as_snapshot()
            RentalPricingSnapshot.objects.create(
                booking=booking,
                days=snapshot["days"],
                daily_rate=snapshot["daily_rate"],
                weekly_rate=snapshot["weekly_rate"],
                monthly_rate=snapshot["monthly_rate"],
                rental_subtotal=snapshot["rental_subtotal"],
                chauffeur_days=snapshot["chauffeur_days"],
                chauffeur_daily_fee=snapshot["chauffeur_daily_fee"],
                chauffeur_fee=snapshot["chauffeur_fee"],
                deposit_amount=snapshot["deposit_amount"],
                total_amount=snapshot["total_amount"],
                commission_rate=snapshot["commission_rate"],
                commission_amount=snapshot["commission_amount"],
                breakdown=snapshot["breakdown"],
            )
            _history(booking, status, changed_by=customer, note="Booking created")

            payment = None
            if status == Status.AWAITING_PAYMENT:
                payment = _create_booking_payment(booking, due_now, payment_method)
                if payment.status == Payment.Status.FAILED:
                    # Payment could not start (gateway not configured or rejected).
                    booking.status = Status.CANCELLED
                    booking.cancelled_at = timezone.now()
                    booking.save(update_fields=["status", "cancelled_at", "updated_at"])
                    _history(booking, Status.CANCELLED, changed_by=None, note=f"Payment could not start: {payment.failure_reason}")
                    raise BookingError(
                        f"Online payment could not start: {payment.failure_reason or 'gateway unavailable'}"
                    )
            elif status == Status.CONFIRMED:
                _on_confirmed(booking, changed_by=customer)

            log_audit(customer, "rental.created", target=booking, description=f"{booking.reference} {booking.total_amount} RWF", request=request)
            booking.pending_payment = payment
            return booking
    except IntegrityError:
        raise BookingError("The vehicle was just booked for these dates. Choose other dates.")


def _on_confirmed(booking: RentalBooking, changed_by=None):
    """Side effects of a confirmed booking: commission and notifications."""
    from apps.notifications.services import notify

    accrue_commission_for_rental(booking)
    notify(
        booking.customer,
        kind="booking_confirmed",
        title=f"Booking confirmed: {booking.reference}",
        body=(
            f"Your {booking.vehicle.title} is booked from {booking.start_date:%d %b %Y} to "
            f"{booking.end_date:%d %b %Y}. Total: RWF {booking.total_amount:,.0f}."
        ),
        url=booking.get_absolute_url(),
    )
    notify(
        booking.provider.user,
        kind="booking_confirmed",
        title=f"New confirmed booking: {booking.reference}",
        body=f"{booking.customer.full_name} booked {booking.vehicle.title} ({booking.start_date} to {booking.end_date}).",
        url=booking.get_absolute_url(),
    )


def accrue_commission_for_rental(booking: RentalBooking):
    """Record platform commission owed by the provider for a confirmed rental."""
    if booking.status not in (Status.CONFIRMED, Status.IN_PROGRESS, Status.COMPLETED):
        return None
    return accrue_commission_from_payments(
        provider=booking.provider,
        booking_amount=booking.total_amount,
        booking_reference=booking.reference,
        rental_booking=booking,
    )


def accrue_commission_from_payments(**kwargs):
    from apps.payments.services import accrue_commission

    return accrue_commission(**kwargs)


@transaction.atomic
def confirm_rental_booking(booking: RentalBooking, payment: Payment | None = None) -> bool:
    """Payment success hook. Returns False when the booking can no longer be confirmed."""
    locked = RentalBooking.objects.select_for_update().select_related("vehicle", "provider__user", "customer").get(pk=booking.pk)
    if locked.status == Status.CONFIRMED:
        return True
    if locked.status != Status.AWAITING_PAYMENT:
        return False
    previous = locked.status
    locked.status = Status.CONFIRMED
    locked.confirmed_at = timezone.now()
    locked.payment_due_at = None
    locked.save(update_fields=["status", "confirmed_at", "payment_due_at", "updated_at"])
    _history(locked, Status.CONFIRMED, changed_by=None, note="Payment confirmed", from_status=previous)
    _on_confirmed(locked)
    log_audit(None, "rental.confirmed", target=locked, description="Confirmed after payment.")
    return True


def approve_rental_booking(booking: RentalBooking, provider_user, note: str = ""):
    """Provider approves a manual-approval booking. Returns a payment when prepayment is needed."""
    if booking.provider.user_id != provider_user.pk:
        raise BookingError("Only the vehicle provider can approve this booking.")
    with transaction.atomic():
        locked = RentalBooking.objects.select_for_update().select_related("vehicle", "customer", "provider").get(pk=booking.pk)
        if locked.status != Status.PENDING_APPROVAL:
            raise BookingError("This booking is not waiting for approval.")
        policy, due_now = payment_requirement(locked.total_amount, locked.payment_policy)
        payment = None
        locked.provider_response = note.strip()[:255]
        if due_now > 0:
            locked.status = Status.AWAITING_PAYMENT
            locked.payment_due_at = timezone.now() + timezone.timedelta(minutes=30)
            locked.save(update_fields=["status", "payment_due_at", "provider_response", "updated_at"])
            _history(locked, Status.AWAITING_PAYMENT, changed_by=provider_user, note="Approved; awaiting customer payment", from_status=Status.PENDING_APPROVAL)
            payment = _create_booking_payment(locked, due_now, Payment.Method.MTN_MOMO)
            if payment.status == Payment.Status.FAILED:
                locked.status = Status.CANCELLED
                locked.cancelled_at = timezone.now()
                locked.save(update_fields=["status", "cancelled_at", "updated_at"])
                _history(locked, Status.CANCELLED, changed_by=None, note=f"Payment could not start: {payment.failure_reason}", from_status=Status.AWAITING_PAYMENT)
                raise BookingError(f"Online payment could not start: {payment.failure_reason}")
            from apps.notifications.services import notify

            notify(
                locked.customer,
                kind="booking",
                title=f"Booking approved: {locked.reference}",
                body="The provider approved your booking. Complete the payment to confirm it.",
                url=locked.get_absolute_url(),
            )
        else:
            locked.status = Status.CONFIRMED
            locked.confirmed_at = timezone.now()
            locked.save(update_fields=["status", "confirmed_at", "provider_response", "updated_at"])
            _history(locked, Status.CONFIRMED, changed_by=provider_user, note="Approved by provider", from_status=Status.PENDING_APPROVAL)
            _on_confirmed(locked, changed_by=provider_user)
        return payment


def reject_rental_booking(booking: RentalBooking, provider_user, reason: str):
    if booking.provider.user_id != provider_user.pk:
        raise BookingError("Only the vehicle provider can reject this booking.")
    if not reason.strip():
        raise BookingError("Give the customer a reason for the rejection.")
    with transaction.atomic():
        locked = RentalBooking.objects.select_for_update().select_related("customer", "vehicle").get(pk=booking.pk)
        if locked.status != Status.PENDING_APPROVAL:
            raise BookingError("This booking is not waiting for approval.")
        previous = locked.status
        locked.status = Status.REJECTED
        locked.provider_response = reason.strip()[:255]
        locked.save(update_fields=["status", "provider_response", "updated_at"])
        _history(locked, Status.REJECTED, changed_by=provider_user, note=reason, from_status=previous)
    from apps.notifications.services import notify

    notify(
        booking.customer,
        kind="booking_cancelled",
        title=f"Booking rejected: {booking.reference}",
        body=f"The provider could not accept this booking. Reason: {reason.strip()}",
        url=booking.get_absolute_url(),
    )
    return locked


def handle_rental_payment_failed(booking: RentalBooking):
    """Called when an online payment for a rental fails or cannot start."""
    with transaction.atomic():
        locked = RentalBooking.objects.select_for_update().get(pk=booking.pk)
        if locked.status != Status.AWAITING_PAYMENT:
            return
        locked.status = Status.CANCELLED
        locked.cancelled_at = timezone.now()
        locked.save(update_fields=["status", "cancelled_at", "updated_at"])
        _history(locked, Status.CANCELLED, changed_by=None, note="Online payment failed or was not completed in time", from_status=Status.AWAITING_PAYMENT)
        Payment.objects.filter(rental_booking=locked, status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING]).update(
            status=Payment.Status.CANCELLED, failure_reason="Booking cancelled."
        )
    from apps.notifications.services import notify

    notify(
        booking.customer,
        kind="booking_cancelled",
        title=f"Booking cancelled: {booking.reference}",
        body="The online payment did not complete, so the booking was released. You can book again.",
        url=booking.get_absolute_url(),
    )


def cancel_rental_booking(booking: RentalBooking, by_user, reason: str = "customer_change_of_plan", note: str = "") -> RentalCancellation:
    """Cancel a booking following the published cancellation policy."""
    if reason not in RentalCancellation.Reason.values:
        reason = RentalCancellation.Reason.CUSTOMER_CHANGE_OF_PLAN

    with transaction.atomic():
        locked = RentalBooking.objects.select_for_update().select_related("vehicle", "provider__user", "customer").get(pk=booking.pk)
        if locked.status not in RentalBooking.CANCELLABLE_STATUSES:
            raise BookingError("This booking can no longer be cancelled online. Contact support for help.")
        is_admin = by_user.is_platform_admin
        is_customer = by_user.pk == locked.customer_id
        is_provider = by_user.pk == locked.provider.user_id
        if not (is_admin or is_customer or is_provider):
            raise BookingError("You do not have permission to cancel this booking.")
        role = RentalCancellation.ActorRole.ADMIN if is_admin else RentalCancellation.ActorRole.PROVIDER if is_provider else RentalCancellation.ActorRole.CUSTOMER
        previous = locked.status

        today = timezone.localdate()
        days_before = (locked.start_date - today).days
        prepaid_payments = list(
            locked.payments.filter(status__in=[Payment.Status.SUCCESSFUL, Payment.Status.PARTIALLY_REFUNDED])
        )
        paid_total = sum((p.refundable_amount for p in prepaid_payments), Decimal("0"))

        full_days = get_int_setting("rental.cancellation.full_refund_days", 3)
        partial_percent = get_decimal_setting("rental.cancellation.partial_refund_percent", "50")
        if paid_total <= 0:
            refund_amount = Decimal("0")
            policy_note = "No online payment was made. Nothing to refund."
        elif not is_customer:
            refund_amount = paid_total
            policy_note = "Cancelled by the provider or platform: full refund of online payments."
        elif days_before >= full_days:
            refund_amount = paid_total
            policy_note = f"Free cancellation: cancelled at least {full_days} days before pickup."
        else:
            refund_amount = _money(paid_total * partial_percent / Decimal("100"))
            policy_note = f"Late cancellation: {partial_percent}% of the online payment is refunded."

        cancellation = RentalCancellation.objects.create(
            booking=locked,
            cancelled_by=by_user,
            cancelled_by_role=role,
            reason=reason,
            note=note.strip(),
            days_before_start=days_before,
            paid_amount=paid_total,
            refund_amount=refund_amount,
            policy_note=policy_note,
        )

        locked.status = Status.CANCELLED
        locked.cancelled_at = timezone.now()
        locked.save(update_fields=["status", "cancelled_at", "updated_at"])
        _history(locked, Status.CANCELLED, changed_by=by_user, note=(note or dict(RentalCancellation.Reason.choices).get(reason, ""))[:255], from_status=previous)

        # Cancel any pending online payments and reverse commission that was never settled.
        Payment.objects.filter(
            rental_booking=locked, status__in=[Payment.Status.PENDING, Payment.Status.PROCESSING]
        ).update(status=Payment.Status.CANCELLED, failure_reason="Booking cancelled.")
        from apps.payments.services import process_refund, request_refund, reverse_booking_commission

        reverse_booking_commission(rental_booking=locked)
        _refund_online_payments(prepaid_payments, refund_amount, f"Rental cancellation {locked.reference}", by_user, request_refund, process_refund)

    log_audit(by_user, "rental.cancelled", target=locked, description=f"{locked.reference}: {reason} ({policy_note})")
    from apps.notifications.services import notify

    notify(
        locked.customer,
        kind="booking_cancelled",
        title=f"Booking cancelled: {locked.reference}",
        body=f"Your booking was cancelled. {policy_note}",
        url=locked.get_absolute_url(),
    )
    notify(
        locked.provider.user,
        kind="booking_cancelled",
        title=f"Booking cancelled: {locked.reference}",
        body=f"{locked.customer.full_name} cancelled {locked.vehicle.title} ({locked.start_date} to {locked.end_date}).",
        url=locked.get_absolute_url(),
    )
    return cancellation


def _refund_online_payments(payments, refund_amount: Decimal, reason: str, actor, request_refund, process_refund):
    """Spread a refund across successful payments (oldest first)."""
    remaining = Decimal(refund_amount)
    for payment in sorted(payments, key=lambda p: p.created_at):
        if remaining <= 0:
            break
        portion = min(remaining, payment.refundable_amount)
        if portion <= 0:
            continue
        try:
            refund = request_refund(payment, portion, reason, requested_by=actor)
        except ValueError:
            continue
        process_refund(refund, actor=actor)
        remaining -= portion


@transaction.atomic
def start_rental_booking(booking: RentalBooking, provider_user) -> RentalBooking:
    if booking.provider.user_id != provider_user.pk:
        raise BookingError("Only the provider can start this rental.")
    locked = RentalBooking.objects.select_for_update().get(pk=booking.pk)
    if locked.status != Status.CONFIRMED:
        raise BookingError("Only confirmed bookings can be started.")
    locked.status = Status.IN_PROGRESS
    locked.save(update_fields=["status", "updated_at"])
    _history(locked, Status.IN_PROGRESS, changed_by=provider_user, note="Vehicle picked up", from_status=Status.CONFIRMED)
    return locked


@transaction.atomic
def complete_rental_booking(booking: RentalBooking, provider_user) -> RentalBooking:
    if booking.provider.user_id != provider_user.pk and not provider_user.is_platform_admin:
        raise BookingError("Only the provider can complete this rental.")
    locked = RentalBooking.objects.select_for_update().select_related("vehicle", "customer").get(pk=booking.pk)
    if locked.status not in (Status.IN_PROGRESS, Status.CONFIRMED):
        raise BookingError("This booking cannot be completed from its current status.")
    previous = locked.status
    locked.status = Status.COMPLETED
    locked.completed_at = timezone.now()
    locked.save(update_fields=["status", "completed_at", "updated_at"])
    locked.vehicle.total_trips = locked.vehicle.total_trips + 1
    locked.vehicle.save(update_fields=["total_trips", "updated_at"])
    _history(locked, Status.COMPLETED, changed_by=provider_user, note="Rental completed", from_status=previous)
    from apps.accounts.services import award_loyalty_points
    from apps.notifications.services import notify

    points = award_loyalty_points(locked.customer, locked.total_amount, f"Rental {locked.reference}", locked.reference)
    try:
        from apps.accounts.services import reward_referral

        reward_referral(locked.customer)
    except Exception:
        pass
    if points:
        notify(
            locked.customer,
            kind="account",
            title=f"You earned {points} loyalty points",
            body=f"Thanks for completing rental {locked.reference}. Your points are ready to use on future bookings.",
            url=reverse("dashboard:customer_home"),
        )

    notify(
        locked.customer,
        kind="booking",
        title=f"Rental completed: {locked.reference}",
        body="Thank you for using Rwanda Vehicle Connect. Share your experience by leaving a review.",
        url=locked.get_absolute_url(),
    )
    return locked



def request_rental_extension(booking: RentalBooking, user, new_end_date, reason: str = "") -> RentalExtension:
    """Customer asks to keep the vehicle for more days."""
    from apps.vehicles.models import VehicleAvailability

    with transaction.atomic():
        locked = RentalBooking.objects.select_for_update().select_related("vehicle", "provider__user", "customer").get(pk=booking.pk)
        if user.pk != locked.customer_id:
            raise BookingError("Only the customer can request an extension.")
        if locked.status not in (Status.CONFIRMED, Status.IN_PROGRESS):
            raise BookingError("Only confirmed or active rentals can be extended.")
        if new_end_date <= locked.end_date:
            raise BookingError("Choose a return date after the current return date.")
        if locked.extensions.filter(status=RentalExtension.Status.REQUESTED).exists():
            raise BookingError("You already have an extension request waiting for the provider.")
        conflict = RentalBooking.objects.filter(
            vehicle=locked.vehicle,
            status__in=RentalBooking.BLOCKING_STATUSES,
            start_date__lt=new_end_date,
            end_date__gt=locked.end_date,
        ).exclude(pk=locked.pk).exists()
        if conflict or VehicleAvailability.objects.filter(
            vehicle=locked.vehicle, start_date__lt=new_end_date, end_date__gt=locked.end_date
        ).exists():
            raise BookingError("The vehicle is not available for the extra dates.")
        extra_days = (new_end_date - locked.end_date).days
        extension = RentalExtension.objects.create(
            booking=locked,
            requested_by=user,
            new_end_date=new_end_date,
            reason=reason.strip(),
            additional_amount=extra_days * locked.daily_rate,
        )
    from apps.notifications.services import notify

    notify(
        locked.provider.user,
        kind="booking",
        title=f"Extension request: {locked.reference}",
        body=f"{locked.customer.full_name} asks to extend the rental to {new_end_date:%d %b %Y}.",
        url=locked.get_absolute_url(),
    )
    return extension


def decide_rental_extension(extension: RentalExtension, actor, approve: bool) -> RentalExtension:
    """Provider or administrator approves or rejects an extension request."""
    with transaction.atomic():
        locked_ext = RentalExtension.objects.select_for_update().select_related("booking", "booking__provider", "booking__customer").get(pk=extension.pk)
        booking = RentalBooking.objects.select_for_update().get(pk=locked_ext.booking_id)
        if actor.pk != booking.provider.user_id and not actor.is_platform_admin:
            raise BookingError("Only the provider can answer an extension request.")
        if locked_ext.status != RentalExtension.Status.REQUESTED:
            raise BookingError("This extension request was already answered.")
        if approve:
            if booking.status not in (Status.CONFIRMED, Status.IN_PROGRESS):
                raise BookingError("This rental is no longer active.")
            locked_ext.status = RentalExtension.Status.APPROVED
            booking.end_date = locked_ext.new_end_date
            booking.total_amount = booking.total_amount + locked_ext.additional_amount
            booking.save(update_fields=["end_date", "total_amount", "updated_at"])
            _history(booking, booking.status, changed_by=actor, note=f"Extended to {locked_ext.new_end_date}", from_status=booking.status)
        else:
            locked_ext.status = RentalExtension.Status.REJECTED
        locked_ext.decided_by = actor
        locked_ext.decided_at = timezone.now()
        locked_ext.save(update_fields=["status", "decided_by", "decided_at"])
    from apps.notifications.services import notify

    outcome = "approved" if approve else "rejected"
    notify(
        booking.customer,
        kind="booking",
        title=f"Extension {outcome}: {booking.reference}",
        body=(
            f"Your rental now ends on {booking.end_date:%d %b %Y}. Additional cost: RWF {locked_ext.additional_amount:,.0f}."
            if approve
            else f"The provider could not extend {booking.reference} to {locked_ext.new_end_date:%d %b %Y}."
        ),
        url=booking.get_absolute_url(),
    )
    return locked_ext


def expire_unpaid_rentals(max_minutes: int | None = None) -> int:
    """Cancel bookings that were not paid within their payment window."""
    from datetime import timedelta

    minutes = max_minutes or 30
    cutoff = timezone.now() - timedelta(minutes=minutes)
    stale = RentalBooking.objects.filter(status=Status.AWAITING_PAYMENT, payment_due_at__lt=cutoff)
    count = 0
    for booking in stale:
        handle_rental_payment_failed(booking)
        count += 1
    return count
