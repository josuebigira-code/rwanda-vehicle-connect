from django import forms
from django.core.exceptions import ValidationError

from apps.core.validators import normalize_rwanda_phone
from apps.locations.models import Place
from apps.payments.models import Payment
from apps.providers.models import Driver
from apps.vehicles.models import Vehicle
from .models import TransportRoute, TransportTrip

DATETIME_WIDGET = forms.DateTimeInput(
    attrs={"class": "form-control", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
)
DATETIME_INPUT_FORMATS = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"]


class TripForm(forms.Form):
    route = forms.ModelChoiceField(
        queryset=TransportRoute.objects.filter(is_active=True).select_related("origin", "destination"),
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label="Select a route",
    )
    departure_time = forms.DateTimeField(widget=DATETIME_WIDGET, input_formats=DATETIME_INPUT_FORMATS, label="Departure date and time")
    expected_arrival_time = forms.DateTimeField(
        required=False, widget=DATETIME_WIDGET, input_formats=DATETIME_INPUT_FORMATS, label="Expected arrival (optional)"
    )
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), required=False, widget=forms.Select(attrs={"class": "form-select"}))
    driver = forms.ModelChoiceField(queryset=Driver.objects.none(), required=False, widget=forms.Select(attrs={"class": "form-select"}))
    total_seats = forms.IntegerField(min_value=1, max_value=80, widget=forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 80}))
    fare = forms.DecimalField(min_value=1, max_digits=10, decimal_places=0, label="Fare per seat (RWF)", widget=forms.NumberInput(attrs={"class": "form-control", "step": 100}))
    booking_deadline = forms.DateTimeField(
        required=False, widget=DATETIME_WIDGET, input_formats=DATETIME_INPUT_FORMATS,
        label="Booking deadline (optional)", help_text="Leave empty to close bookings 2 hours before departure (configurable).",
    )
    pickup_location = forms.CharField(
        required=False, max_length=255, label="Pickup location",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Nyabugogo Bus Park, bay 4"}),
    )
    pickup_place = forms.ModelChoiceField(
        queryset=Place.objects.filter(is_active=True).order_by("name"), required=False,
        widget=forms.Select(attrs={"class": "form-select"}), label="Pickup town / point (optional)",
    )

    def __init__(self, *args, provider=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = provider
        if provider is not None:
            self.fields["vehicle"].queryset = Vehicle.objects.filter(provider=provider, status=Vehicle.Status.ACTIVE).order_by("make", "model")
            self.fields["driver"].queryset = Driver.objects.filter(provider=provider).order_by("full_name")
        self.fields["vehicle"].label_from_instance = lambda v: f"{v.title} ({v.seats} seats)"
        self.fields["driver"].label_from_instance = lambda d: f"{d.full_name} ({d.phone})"

    def clean(self):
        cleaned = super().clean()
        departure = cleaned.get("departure_time")
        arrival = cleaned.get("expected_arrival_time")
        deadline = cleaned.get("booking_deadline")
        if departure and arrival and arrival <= departure:
            self.add_error("expected_arrival_time", "The expected arrival must be after the departure time.")
        if departure and deadline and deadline >= departure:
            self.add_error("booking_deadline", "The booking deadline must be before the departure time.")
        return cleaned


class SeatHoldForm(forms.Form):
    contact_phone = forms.CharField(
        max_length=20, required=False, label="Contact phone for this trip",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "0788 123 456", "inputmode": "tel"}),
    )
    payment_method = forms.ChoiceField(
        choices=[(Payment.Method.MTN_MOMO, "MTN Mobile Money"), (Payment.Method.AIRTEL_MONEY, "Airtel Money")],
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Pay with",
    )
    accept_terms = forms.BooleanField(
        label="I accept the booking and cancellation rules for this trip",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def clean_contact_phone(self):
        phone = (self.cleaned_data.get("contact_phone") or "").strip()
        if not phone:
            return ""
        try:
            return normalize_rwanda_phone(phone)
        except ValidationError:
            raise ValidationError("Enter a valid Rwandan mobile number, for example 0788123456.")


class TripStatusForm(forms.Form):
    STATUS_CHOICES = [
        ("boarding", "Boarding"),
        ("departed", "Departed"),
        ("delayed", "Delayed"),
        ("arrived", "Arrived"),
        ("cancelled", "Cancelled"),
    ]
    status = forms.ChoiceField(choices=STATUS_CHOICES, widget=forms.Select(attrs={"class": "form-select"}))
    delay_minutes = forms.IntegerField(min_value=0, max_value=600, required=False, widget=forms.NumberInput(attrs={"class": "form-control", "min": 0}))
    note = forms.CharField(
        required=False, widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Reason or note for passengers"})
    )


class TripCancelForm(forms.Form):
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Tell the customer why you are cancelling"}),
        label="Reason for cancelling",
    )


class RecurringScheduleForm(forms.Form):
    WEEKDAY_CHOICES = [
        (0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"), (4, "Friday"), (5, "Saturday"), (6, "Sunday"),
    ]
    route = forms.ModelChoiceField(queryset=TransportRoute.objects.filter(is_active=True).select_related("origin", "destination"), widget=forms.Select(attrs={"class": "form-select"}))
    weekdays = forms.MultipleChoiceField(choices=WEEKDAY_CHOICES, widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}))
    departure_time = forms.TimeField(widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}))
    fare = forms.DecimalField(min_value=1, max_digits=10, decimal_places=0, widget=forms.NumberInput(attrs={"class": "form-control", "step": 100}))
    total_seats = forms.IntegerField(min_value=1, max_value=80, widget=forms.NumberInput(attrs={"class": "form-control"}))
    booking_deadline_minutes = forms.IntegerField(min_value=15, max_value=2880, initial=120, widget=forms.NumberInput(attrs={"class": "form-control"}))
    vehicle = forms.ModelChoiceField(queryset=Vehicle.objects.none(), required=False, widget=forms.Select(attrs={"class": "form-select"}))
    driver = forms.ModelChoiceField(queryset=Driver.objects.none(), required=False, widget=forms.Select(attrs={"class": "form-select"}))
    pickup_location = forms.CharField(required=False, max_length=255, widget=forms.TextInput(attrs={"class": "form-control"}))
    start_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))
    end_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))

    def __init__(self, *args, provider=None, **kwargs):
        super().__init__(*args, **kwargs)
        if provider is not None:
            self.fields["vehicle"].queryset = Vehicle.objects.filter(provider=provider, status=Vehicle.Status.ACTIVE)
            self.fields["driver"].queryset = Driver.objects.filter(provider=provider)

    def clean_weekdays(self):
        days = self.cleaned_data.get("weekdays") or []
        if not days:
            raise ValidationError("Select at least one weekday.")
        return [int(d) for d in days]
