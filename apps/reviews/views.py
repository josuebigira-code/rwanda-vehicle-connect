from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from apps.rentals.models import RentalBooking
from apps.shared_transport.models import PassengerBooking
from .forms import ReviewForm, ReviewReplyForm
from .models import Review
from .services import (
    ReviewError,
    reply_to_review,
    submit_passenger_review,
    submit_rental_review,
)


@login_required
@require_POST
def review_rental(request, reference):
    booking = get_object_or_404(RentalBooking.objects.select_related("customer", "provider"), reference=reference)
    if booking.customer_id != request.user.pk:
        from django.http import Http404

        raise Http404("Booking not found.")
    form = ReviewForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a rating from 1 to 5 stars.")
        return redirect(booking.get_absolute_url())
    try:
        submit_rental_review(
            booking, request.user, form.cleaned_data["rating"], form.cleaned_data.get("title", ""), form.cleaned_data.get("comment", "")
        )
        messages.success(request, "Thank you. Your review was published.")
    except ReviewError as exc:
        messages.error(request, str(exc))
    return redirect(booking.get_absolute_url())


@login_required
@require_POST
def review_passenger(request, reference):
    booking = get_object_or_404(PassengerBooking.objects.select_related("customer", "provider"), reference=reference)
    if booking.customer_id != request.user.pk:
        from django.http import Http404

        raise Http404("Booking not found.")
    form = ReviewForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a rating from 1 to 5 stars.")
        return redirect(booking.get_absolute_url())
    try:
        submit_passenger_review(
            booking, request.user, form.cleaned_data["rating"], form.cleaned_data.get("title", ""), form.cleaned_data.get("comment", "")
        )
        messages.success(request, "Thank you. Your review was published.")
    except ReviewError as exc:
        messages.error(request, str(exc))
    return redirect(booking.get_absolute_url())


@login_required
@require_POST
def reply_review(request, pk):
    review = get_object_or_404(Review.objects.select_related("provider__user"), pk=pk)
    form = ReviewReplyForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Write a reply before sending.")
        return redirect("dashboard:provider_reviews")
    try:
        reply_to_review(review, request.user, form.cleaned_data["reply"])
        messages.success(request, "Your reply was published.")
    except ReviewError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:provider_reviews")
