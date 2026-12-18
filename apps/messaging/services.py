"""Messaging services: conversation creation, access checks and unread counts."""
from django.db.models import Count, F, Q
from django.utils import timezone

from apps.core.services import log_audit
from .models import Conversation, Message


def user_can_access(user, conversation: Conversation) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_platform_admin:
        return True
    return conversation.participants.filter(pk=user.pk).exists()


def conversations_for(user):
    return (
        Conversation.objects.filter(participants=user)
        .annotate(
            unread=Count("messages", filter=~Q(messages__sender=user) & ~Q(messages__read_by=user), distinct=True),
            message_count=Count("messages", distinct=True),
        )
        .prefetch_related("participants")
        .order_by(F("last_message_at").desc(nulls_last=True), "-created_at")
    )


def unread_message_count(user) -> int:
    if not getattr(user, "is_authenticated", False):
        return 0
    return Message.objects.filter(conversation__participants=user).exclude(sender=user).exclude(read_by=user).count()


def get_or_create_conversation(*, user, provider, rental_booking=None, passenger_booking=None, subject="", initial_message=""):
    """Open (or reuse) a thread between a customer and a provider."""
    provider_user = provider.user
    if user.pk == provider_user.pk:
        raise ValueError("You cannot start a conversation with yourself.")
    qs = Conversation.objects.filter(participants=user, participants__pk=provider_user.pk)
    if rental_booking is not None:
        qs = qs.filter(rental_booking=rental_booking)
    elif passenger_booking is not None:
        qs = qs.filter(passenger_booking=passenger_booking)
    else:
        qs = qs.filter(rental_booking__isnull=True, passenger_booking__isnull=True)
    conversation = qs.distinct().first()
    if conversation is None:
        if rental_booking is not None:
            subject = subject or f"Rental booking {rental_booking.reference}"
        elif passenger_booking is not None:
            subject = subject or f"Trip booking {passenger_booking.reference}"
        conversation = Conversation.objects.create(
            subject=(subject or f"Question for {provider.display_name}")[:200],
            created_by=user,
            rental_booking=rental_booking,
            passenger_booking=passenger_booking,
        )
        conversation.participants.add(user, provider_user)
    if initial_message and initial_message.strip():
        send_message(conversation, user, initial_message)
    return conversation


def send_message(conversation: Conversation, sender, body: str) -> Message:
    body = (body or "").strip()
    if not body:
        raise ValueError("Write a message before sending.")
    if not user_can_access(sender, conversation):
        raise PermissionError("You are not a participant in this conversation.")
    message = Message.objects.create(conversation=conversation, sender=sender, body=body[:5000])
    message.read_by.add(sender)
    conversation.last_message_at = timezone.now()
    conversation.save(update_fields=["last_message_at", "updated_at"])

    from apps.notifications.services import notify
    from django.urls import reverse

    for participant in conversation.participants.exclude(pk=sender.pk):
        notify(
            participant,
            kind="message",
            title=f"New message from {sender.get_short_name()}",
            body=body[:300],
            url=reverse("messaging:conversation", args=[conversation.pk]),
        )
    return message


def mark_conversation_read(conversation: Conversation, user):
    """Mark every message not sent by `user` as read by `user`."""
    unread = conversation.messages.exclude(sender=user).exclude(read_by=user)
    for message in unread:
        message.read_by.add(user)
    return unread.count()


def log_conversation_started(conversation, user, request=None):
    log_audit(user, "messaging.started", target=conversation, description=conversation.subject, request=request)
