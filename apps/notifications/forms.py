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
            "sms": "SMS notifications (not yet available)",
            "booking_updates": "Booking updates and cancellations",
            "trip_updates": "Trip reminders and departure changes",
            "messages": "New messages from customers or providers",
            "payments": "Payments, refunds and subscription notices",
            "marketing": "News, offers and platform updates",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sms"].disabled = True
        self.fields["sms"].help_text = "SMS is planned but no SMS provider is connected yet."
