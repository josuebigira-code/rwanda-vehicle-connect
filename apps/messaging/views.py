from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from apps.core.decorators import rate_limit
from apps.providers.models import ProviderProfile
from .forms import ReplyForm, StartConversationForm
from .models import Conversation, Message
from .services import (
    conversations_for,
    get_or_create_conversation,
    log_conversation_started,
    mark_conversation_read,
    send_message,
    user_can_access,
)


class InboxView(LoginRequiredMixin, ListView):
    template_name = "messaging/inbox.html"
    context_object_name = "conversations"

    def get_queryset(self):
        return conversations_for(self.request.user)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        for conversation in ctx["conversations"]:
            conversation.other_user = conversation.other_participant(self.request.user)
            conversation.last_message = conversation.messages.order_by("-created_at").first()
        return ctx


class ConversationDetailView(LoginRequiredMixin, ListView):
    template_name = "messaging/conversation.html"
    context_object_name = "messages"
    paginate_by = 50

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.conversation = get_object_or_404(
            Conversation.objects.prefetch_related("participants").select_related(
                "rental_booking", "passenger_booking"
            ),
            pk=kwargs["pk"],
        )
        if not user_can_access(request.user, self.conversation):
            raise Http404("Conversation not found.")
        if request.method == "POST":
            return self._handle_post(request)
        return super().dispatch(request, *args, **kwargs)

    @rate_limit("messaging", limit=60, window_seconds=60)
    def _handle_post(self, request):
        form = ReplyForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Write a message before sending.")
            return redirect("messaging:conversation", pk=self.conversation.pk)
        message = send_message(self.conversation, request.user, form.cleaned_data["body"])
        if request.headers.get("HX-Request"):
            return render(request, "messaging/partials/message.html", {"message": message, "request": request})
        return redirect(f"{reverse('messaging:conversation', args=[self.conversation.pk])}#message-{message.pk}")

    def get_queryset(self):
        mark_conversation_read(self.conversation, self.request.user)
        return self.conversation.messages.select_related("sender").prefetch_related("read_by")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["conversation"] = self.conversation
        ctx["other"] = self.conversation.other_participant(self.request.user)
        ctx["form"] = ReplyForm()
        return ctx


@login_required
@rate_limit("messaging", limit=30, window_seconds=60)
def start_conversation(request):
    provider = get_object_or_404(ProviderProfile, slug=request.POST.get("provider") or request.GET.get("provider"))
    rental_booking = None
    passenger_booking = None

    rental_ref = request.POST.get("rental") or request.GET.get("rental")
    if rental_ref:
        from apps.rentals.models import RentalBooking

        rental_booking = get_object_or_404(RentalBooking, reference=rental_ref)
        allowed = request.user.pk in (rental_booking.customer_id, rental_booking.provider.user_id) or request.user.is_platform_admin
        if not allowed or rental_booking.provider_id != provider.pk:
            raise Http404("Booking not found.")
        provider = rental_booking.provider

    passenger_ref = request.POST.get("passenger") or request.GET.get("passenger")
    if passenger_ref:
        from apps.shared_transport.models import PassengerBooking

        passenger_booking = get_object_or_404(PassengerBooking, reference=passenger_ref)
        allowed = request.user.pk in (passenger_booking.customer_id, passenger_booking.provider.user_id) or request.user.is_platform_admin
        if not allowed or passenger_booking.provider_id != provider.pk:
            raise Http404("Booking not found.")
        provider = passenger_booking.provider

    if provider.user_id == request.user.pk:
        messages.info(request, "This is your own provider account.")
        return redirect("messaging:inbox")

    default_subject = (
        f"Rental booking {rental_booking.reference}" if rental_booking
        else f"Trip booking {passenger_booking.reference}" if passenger_booking
        else f"Question for {provider.display_name}"
    )
    form = StartConversationForm(request.POST or None, initial={"subject": default_subject})
    if request.method == "POST" and form.is_valid():
        conversation = get_or_create_conversation(
            user=request.user,
            provider=provider,
            rental_booking=rental_booking,
            passenger_booking=passenger_booking,
            subject=form.cleaned_data["subject"],
            initial_message=form.cleaned_data["body"],
        )
        log_conversation_started(conversation, request.user, request)
        messages.success(request, "Your message was sent.")
        return redirect("messaging:conversation", pk=conversation.pk)
    return render(
        request,
        "messaging/start.html",
        {"form": form, "provider": provider, "rental_booking": rental_booking, "passenger_booking": passenger_booking},
    )
