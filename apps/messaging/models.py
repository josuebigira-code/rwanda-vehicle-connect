"""Internal conversation threads between customers and providers."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Conversation(TimeStampedModel):
    participants = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="conversations")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    subject = models.CharField(max_length=200)
    rental_booking = models.ForeignKey(
        "rentals.RentalBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="conversations"
    )
    passenger_booking = models.ForeignKey(
        "shared_transport.PassengerBooking", null=True, blank=True, on_delete=models.SET_NULL, related_name="conversations"
    )
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-last_message_at", "-created_at"]

    def __str__(self):
        return self.subject

    def other_participant(self, user):
        return self.participants.exclude(pk=user.pk).first()


class Message(TimeStampedModel):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages")
    body = models.TextField()
    read_by = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="read_messages")

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["conversation", "created_at"])]

    def __str__(self):
        return f"{self.sender.email}: {self.body[:40]}"
