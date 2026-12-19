from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings

from apps.core.testing import make_customer, make_district, make_provider
from .models import Notification, NotificationPreference
from .services import notify, get_preferences
from .sms import SmsError, normalise_phone, send_sms
from .tasks import send_notification_email, send_notification_sms


class SmsHelperTests(TestCase):
    def test_normalise_phone_accepts_local_and_international_formats(self):
        self.assertEqual(normalise_phone("0788123456"), "+250788123456")
        self.assertEqual(normalise_phone("+250 788 123 456"), "+250788123456")
        self.assertEqual(normalise_phone("250788123456"), "+250788123456")
        self.assertEqual(normalise_phone(""), "")

    @override_settings(SMS_PROVIDER="console")
    def test_console_provider_accepts_message(self):
        result = send_sms("0788123456", "Hello")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "console")
        self.assertEqual(result["to"], "+250788123456")

    @override_settings(
        SMS_PROVIDER="africastalking",
        AFRICASTALKING_USERNAME="sandbox",
        AFRICASTALKING_API_KEY="key",
        AFRICASTALKING_BASE_URL="https://api.africastalking.com",
    )
    def test_africastalking_success_and_failure(self):
        accepted = {"SMSMessageData": {"Recipients": [{"statusCode": 101, "messageId": "ATXid_1"}]}}
        with patch("apps.notifications.sms._post", return_value=(201, __import__("json").dumps(accepted))) as mocked:
            result = send_sms("0788123456", "Hello")
        self.assertEqual(result["provider"], "africastalking")
        self.assertEqual(result["message_id"], "ATXid_1")
        sent_body = mocked.call_args.args[1]
        self.assertIn(b"username=sandbox", sent_body)
        self.assertIn(b"to=%2B250788123456", sent_body)

        rejected = {"SMSMessageData": {"Recipients": [{"statusCode": 403, "status": "Invalid sender"}]}}
        with patch("apps.notifications.sms._post", return_value=(201, __import__("json").dumps(rejected))):
            with self.assertRaises(SmsError):
                send_sms("0788123456", "Hello")

    @override_settings(
        SMS_PROVIDER="twilio",
        TWILIO_ACCOUNT_SID="AC123",
        TWILIO_AUTH_TOKEN="secret",
        TWILIO_FROM_NUMBER="+1234567890",
    )
    def test_twilio_success(self):
        with patch("apps.notifications.sms._post", return_value=(201, '{"sid": "SM123"}')):
            result = send_sms("0788123456", "Hello")
        self.assertEqual(result["provider"], "twilio")
        self.assertEqual(result["message_id"], "SM123")

    def test_unknown_provider_is_reported(self):
        with override_settings(SMS_PROVIDER="unknown"):
            with self.assertRaises(SmsError):
                send_sms("0788123456", "Hello")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SMS_PROVIDER="console")
class NotificationDeliveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.customer = make_customer(phone="0788123456")

    def make_notification(self, user=None):
        return Notification.objects.create(
            user=user or self.customer,
            kind=Notification.Kind.BOOKING,
            title="Booking confirmed",
            body="Your booking is confirmed.",
        )

    def test_email_task_sends_once(self):
        notification = self.make_notification()
        self.assertEqual(send_notification_email(notification.pk), "sent")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Booking confirmed", mail.outbox[0].subject)
        self.assertEqual(send_notification_email(notification.pk), "already-sent")
        self.assertEqual(len(mail.outbox), 1)

    def test_sms_task_sends_when_preference_enabled(self):
        prefs = get_preferences(self.customer)
        prefs.sms = True
        prefs.save(update_fields=["sms", "updated_at"])
        notification = self.make_notification()
        with patch("apps.notifications.sms._post") as mocked:
            self.assertEqual(send_notification_sms(notification.pk), "sent")
            mocked.assert_not_called()
        notification.refresh_from_db()
        self.assertTrue(notification.sms_sent)
        self.assertEqual(send_notification_sms(notification.pk), "already-sent")

    def test_sms_task_skips_when_preference_disabled(self):
        notification = self.make_notification()
        self.assertEqual(send_notification_sms(notification.pk), "skipped")
        notification.refresh_from_db()
        self.assertFalse(notification.sms_sent)

    def test_sms_task_skips_user_without_phone(self):
        user = make_customer("nophone@example.com", phone=None)
        prefs = get_preferences(user)
        prefs.sms = True
        prefs.save(update_fields=["sms", "updated_at"])
        notification = self.make_notification(user)
        self.assertEqual(send_notification_sms(notification.pk), "skipped")

    def test_notify_respects_disabled_topic(self):
        prefs = get_preferences(self.customer)
        prefs.email = False
        prefs.booking_updates = False
        prefs.save()
        result = notify(self.customer, kind="booking_confirmed", title="Should not appear")
        self.assertIsNone(result)
        self.assertFalse(Notification.objects.filter(user=self.customer).exists())

    def test_preferences_form_enables_sms_with_console_provider(self):
        from .forms import NotificationPreferenceForm

        form = NotificationPreferenceForm()
        self.assertFalse(form.fields["sms"].disabled)
