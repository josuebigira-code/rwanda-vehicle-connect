from django import forms

from .models import NotificationPreference


class NotificationPreferenceForm(forms.ModelForm):
    class Meta:
        model = NotificationPreference
        fields = ["in_app", "email", "sms", "booking_updates", "trip_updates", "messages", "payments", "marketing"]
        widgets = {field: forms.CheckboxInput(attrs={"class": "form-check-input"}) for field in fields}
        labels = {
            "in_app": "Show notifications inside the website",
            "email": "Send me e-mail notifications",
            "sms": "Send me SMS notifications",
            "booking_updates": "Booking updates and cancellations",
            "trip_updates": "Trip reminders and departure changes",
            "messages": "New messages from customers or providers",
            "payments": "Payments, refunds and subscription notices",
            "marketing": "News, offers and platform updates",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .sms import sms_is_configured, sms_provider

        if not sms_is_configured():
            self.fields["sms"].disabled = True
            self.fields["sms"].help_text = "SMS is not configured on this site yet."
        elif sms_provider() == "console":
            self.fields["sms"].help_text = "Sent to the phone number in your profile. Development mode logs the message."
        else:
            self.fields["sms"].help_text = "Sent to the phone number in your profile."
