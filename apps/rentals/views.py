from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import DetailView

from apps.payments.models import Payment
from apps.vehicles.models import Vehicle
from .forms import RentalBookingForm, RentalCancellationForm, RentalExtensionForm
from .models import RentalBooking, RentalExtension
from .services import (
    BookingError,
    approve_rental_booking,
    cancel_rental_booking,
    complete_rental_booking,
    create_rental_booking,
    decide_rental_extension,
    reject_rental_booking,
    request_rental_extension,
    start_rental_booking,
)


def _redirect_to_payment_or_booking(request, booking):
    payment = getattr(booking, "pending_payment", None)
    if payment is not None:
        if payment.checkout_url:
            return redirect(payment.checkout_url)
        if payment.status == Payment.Status.PROCESSING:
            return redirect("payments:pending", reference=payment.reference)
        messages.error(request, payment.failure_reason or "The payment could not start.")
        return redirect("payments:return", reference=payment.reference)
    return redirect("rentals:detail", reference=booking.reference)


@login_required
@require_POST
def book_vehicle(request, pk):
    vehicle = get_object_or_404(
        Vehicle.objects.select_related("provider", "provider__user", "category", "district"), pk=pk
    )
    if not vehicle.is_public and vehicle.provider.user_id != request.user.pk:
        raise Http404("Vehicle not found.")
    form = RentalBookingForm(request.POST, vehicle=vehicle)
    if not form.is_valid():
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, error)
        return redirect(f"{vehicle.get_absolute_url()}?start_date={request.POST.get('start_date', '')}&end_date={request.POST.get('end_date', '')}")
    try:
        booking = create_rental_booking(
            customer=request.user,
            vehicle=vehicle,
            start_date=form.cleaned_data["start_date"],
            end_date=form.cleaned_data["end_date"],
            arrangement=form.cleaned_data["arrangement"],
            pickup_place=form.cleaned_data.get("pickup_place"),
            pickup_address=form.cleaned_data.get("pickup_address", ""),
            customer_notes=form.cleaned_data.get("customer_notes", ""),
            payment_method=form.cleaned_data.get("payment_method") or Payment.Method.MTN_MOMO,
            request=request,
        )
    except BookingError as exc:
        messages.error(request, str(exc))
        return redirect(vehicle.get_absolute_url())

    if booking.status == RentalBooking.Status.PENDING_APPROVAL:
        messages.success(
            request,
            f"Booking request {booking.reference} was sent to the provider. You will be notified when it is approved.",
        )
    elif booking.status == RentalBooking.Status.CONFIRMED:
        messages.success(request, f"Booking confirmed. Your reference is {booking.reference}.")
    else:
        messages.info(request, f"Booking {booking.reference} is reserved. Complete the payment to confirm it.")
    return _redirect_to_payment_or_booking(request, booking)


class RentalDetailView(LoginRequiredMixin, DetailView):
    template_name = "rentals/detail.html"
    context_object_name = "booking"
    slug_url_kwarg = "reference"
    slug_field = "reference"

    def get_queryset(self):
        qs = RentalBooking.objects.select_related(
            "vehicle", "vehicle__category", "vehicle__district", "customer", "provider", "provider__user",
            "pickup_place", "driver", "pricing_snapshot",
        ).prefetch_related("status_history__changed_by", "payments__refunds", "vehicle__images")
        booking = qs.filter(reference=self.kwargs["reference"]).first()
        if booking is None:
            raise Http404("Booking not found.")
        user = self.request.user
        if not (user.is_platform_admin or user.pk in (booking.customer_id, booking.provider.user_id)):
            raise Http404("Booking not found.")
        return qs.filter(pk=booking.pk)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        booking = self.object
        ctx["can_cancel"] = booking.can_cancel and self.request.user.pk == booking.customer_id
        ctx["can_review"] = booking.can_review and self.request.user.pk == booking.customer_id
        ctx["is_provider_view"] = self.request.user.pk == booking.provider.user_id
        ctx["cancellation"] = getattr(booking, "cancellation", None)
        try:
            ctx["review"] = booking.review
        except Exception:
            ctx["review"] = None
        ctx["payments"] = booking.payments.select_related("provider").prefetch_related("refunds")
        ctx["cancel_form"] = RentalCancellationForm()
        ctx["status_history"] = booking.status_history.select_related("changed_by")
        ctx["is_customer_view"] = self.request.user.pk == booking.customer_id
        ctx["extensions"] = booking.extensions.select_related("requested_by", "decided_by")
        ctx["extension_form"] = RentalExtensionForm(booking=booking)
        return ctx


@login_required
@require_POST
def cancel_rental(request, reference):
    booking = get_object_or_404(
        RentalBooking.objects.select_related("customer", "provider", "vehicle"), reference=reference
    )
    user = request.user
    if not (user.is_platform_admin or user.pk in (booking.customer_id, booking.provider.user_id)):
        raise Http404("Booking not found.")
    form = RentalCancellationForm(request.POST)
    reason = form.cleaned_data["reason"] if form.is_valid() else "customer_change_of_plan"
    note = form.cleaned_data.get("note", "") if form.is_valid() else ""
    if user.pk == booking.provider.user_id and reason == "customer_change_of_plan":
        reason = "provider_unavailable"
    try:
        cancellation = cancel_rental_booking(booking, user, reason=reason, note=note)
    except BookingError as exc:
        messages.error(request, str(exc))
        return redirect(booking.get_absolute_url())
    if cancellation.refund_amount > 0:
        messages.success(
            request,
            f"Booking {booking.reference} was cancelled. A refund of RWF {cancellation.refund_amount:,.0f} was recorded.",
        )
    else:
        messages.success(request, f"Booking {booking.reference} was cancelled.")
    return redirect(booking.get_absolute_url())


@login_required
@require_POST
def request_extension(request, reference):
    booking = get_object_or_404(RentalBooking.objects.select_related("customer", "provider__user"), reference=reference)
    if request.user.pk != booking.customer_id:
        raise Http404("Booking not found.")
    form = RentalExtensionForm(request.POST, booking=booking)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(booking.get_absolute_url())
    try:
        extension = request_rental_extension(booking, request.user, form.cleaned_data["new_end_date"], form.cleaned_data.get("reason", ""))
    except BookingError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"Extension requested to {extension.new_end_date:%d %b %Y}. Additional cost: RWF {extension.additional_amount:,.0f}.",
        )
    return redirect(booking.get_absolute_url())


@login_required
@require_POST
def extension_action(request, reference, pk, action):
    extension = get_object_or_404(RentalExtension.objects.select_related("booking__provider", "booking__customer"), pk=pk, booking__reference=reference)
    booking = extension.booking
    if request.user.pk != booking.provider.user_id and not request.user.is_platform_admin:
        raise Http404("Extension not found.")
    if action not in ("approve", "reject"):
        raise Http404("Unknown action.")
    try:
        decide_rental_extension(extension, request.user, approve=action == "approve")
        messages.success(request, f"Extension {action}d.")
    except BookingError as exc:
        messages.error(request, str(exc))
    return redirect(booking.get_absolute_url())


@login_required
@require_POST
def provider_action(request, reference, action):
    booking = get_object_or_404(RentalBooking.objects.select_related("provider", "customer", "vehicle"), reference=reference)
    if request.user.pk != booking.provider.user_id and not request.user.is_platform_admin:
        raise Http404("Booking not found.")
    if action == "approve":
        try:
            payment = approve_rental_booking(booking, booking.provider.user, note=request.POST.get("note", ""))
            messages.success(request, "Booking approved.")
            if payment is not None:
                messages.info(request, "The customer was asked to pay online before the booking is confirmed.")
        except BookingError as exc:
            messages.error(request, str(exc))
    elif action == "reject":
        try:
            reject_rental_booking(booking, booking.provider.user, request.POST.get("reason", ""))
            messages.success(request, "Booking rejected. The customer was notified.")
        except BookingError as exc:
            messages.error(request, str(exc))
    elif action == "start":
        try:
            start_rental_booking(booking, booking.provider.user)
            messages.success(request, "Rental marked as in progress.")
        except BookingError as exc:
            messages.error(request, str(exc))
    elif action == "complete":
        try:
            complete_rental_booking(booking, request.user)
            messages.success(request, "Rental completed.")
        except BookingError as exc:
            messages.error(request, str(exc))
    else:
        raise Http404("Unknown action.")
    return redirect(reverse("rentals:detail", args=[booking.reference]))
