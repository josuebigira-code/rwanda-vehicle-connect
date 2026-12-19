from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.testing import make_customer, make_district, make_provider
from .models import Conversation
from .services import (
    conversations_for,
    get_or_create_conversation,
    mark_conversation_read,
    send_message,
    unread_message_count,
    user_can_access,
)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class MessagingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        district = make_district()
        cls.provider = make_provider(district=district)
        cls.customer = make_customer()
        cls.stranger = make_customer("stranger@example.com", phone="0788000009")

    def test_conversation_creation_adds_both_participants_and_first_message(self):
        conversation = get_or_create_conversation(
            user=self.customer, provider=self.provider, subject="Question", initial_message="Hello"
        )
        self.assertEqual(conversation.participants.count(), 2)
        self.assertEqual(conversation.messages.count(), 1)
        self.assertTrue(user_can_access(self.customer, conversation))
        self.assertTrue(user_can_access(self.provider.user, conversation))
        self.assertFalse(user_can_access(self.stranger, conversation))

    def test_new_message_notifies_other_participant_and_counts_unread(self):
        conversation = get_or_create_conversation(user=self.customer, provider=self.provider, subject="Question")
        message = send_message(conversation, self.customer, "Is the car available?")
        provider_notifications = self.provider.user.notifications.filter(kind="message")
        self.assertEqual(provider_notifications.count(), 1)
        self.assertIn("New message", provider_notifications.first().title)
        self.assertEqual(unread_message_count(self.provider.user), 1)
        self.assertEqual(unread_message_count(self.customer), 0)
        mark_conversation_read(conversation, self.provider.user)
        self.assertEqual(unread_message_count(self.provider.user), 0)
        self.assertTrue(message.read_by.filter(pk=self.provider.user.pk).exists())

    def test_outsider_cannot_send_message(self):
        conversation = get_or_create_conversation(user=self.customer, provider=self.provider, subject="Question")
        with self.assertRaises(PermissionError):
            send_message(conversation, self.stranger, "Intrusion")

    def test_conversation_page_blocks_outsider(self):
        conversation = get_or_create_conversation(
            user=self.customer, provider=self.provider, subject="Question", initial_message="Hi"
        )
        self.client.force_login(self.stranger)
        response = self.client.get(reverse("messaging:conversation", args=[conversation.pk]))
        self.assertEqual(response.status_code, 404)

        self.client.force_login(self.customer)
        response = self.client.get(reverse("messaging:conversation", args=[conversation.pk]))
        self.assertEqual(response.status_code, 200)

    def test_inbox_lists_only_own_conversations(self):
        conversation = get_or_create_conversation(user=self.customer, provider=self.provider, subject="Mine")
        self.assertEqual(list(conversations_for(self.customer)), [conversation])
        self.assertEqual(list(conversations_for(self.stranger)), [])
        self.client.force_login(self.customer)
        response = self.client.get(reverse("messaging:inbox"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Mine")
