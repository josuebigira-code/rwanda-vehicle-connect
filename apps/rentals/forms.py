from datetime import date

from django import forms

from apps.locations.models import Place
from apps.payments.models import Payment
from .models import RentalBooking, RentalCancellation, RentalExtension


class RentalBookingForm(forms.Form):
    start_date = forms.DateField(
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        label="Pickup date",
    )
    end_date = forms.DateField(
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        label="Return date",
    )
    arrangement = forms.ChoiceField(
        choices=RentalBooking.Arrangement.choices,
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        label="Rental arrangement",
    )
    pickup_place = forms.ModelChoiceField(
        queryset=Place.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Pickup town / point (optional)",
        empty_label="Provider's pickup address",
    )
    pickup_address = forms.CharField(
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Where should the vehicle be delivered or collected?"}),
        label="Pickup address (optional)",
    )
    customer_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Anything the provider should know?"}),
        label="Notes for the provider (optional)",
    )
    payment_method = forms.ChoiceField(
        required=False,
        choices=[
            (Payment.Method.MTN_MOMO, "MTN Mobile Money"),
            (Payment.Method.AIRTEL_MONEY, "Airtel Money"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Online payment method (only used when an online payment is required)",
    )

    def __init__(self, *args, vehicle=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.vehicle = vehicle
        self.fields["pickup_place"].queryset = Place.objects.filter(is_active=True).select_related("district").order_by("name")
        if vehicle is not None:
            allowed = []
            if vehicle.supports_self_drive:
                allowed.append(("self_drive", "Self-drive"))
            if vehicle.supports_chauffeur:
                allowed.append(("chauffeur", "Chauffeur-driven"))
            self.fields["arrangement"].choices = allowed or [("self_drive", "Self-drive")]
            self.fields["arrangement"].initial = allowed[0][0] if allowed else "self_drive"
            if vehicle.instant_booking is False:
                self.fields["customer_notes"].help_text = "This provider reviews each booking before confirming it."
        self.fields["payment_method"].initial = Payment.Method.MTN_MOMO

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and start < date.today():
            self.add_error("start_date", "The pickup date cannot be in the past.")
        if start and end and end <= start:
            self.add_error("end_date", "The return date must be after the pickup date.")
        arrangement = cleaned.get("arrangement")
        if self.vehicle is not None and arrangement:
            if arrangement == "self_drive" and not self.vehicle.supports_self_drive:
                self.add_error("arrangement", "This vehicle is offered with a chauffeur only.")
            if arrangement == "chauffeur" and not self.vehicle.supports_chauffeur:
                self.add_error("arrangement", "This vehicle is offered for self-drive only.")
        return cleaned


class RentalExtensionForm(forms.Form):
    new_end_date = forms.DateField(
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        label="New return date",
    )
    reason = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Why do you need more days? (optional)"}),
        label="Reason (optional)",
    )

    def __init__(self, *args, booking=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.booking = booking
        if booking is not None:
            self.fields["new_end_date"].widget.attrs["min"] = booking.end_date.isoformat()

    def clean_new_end_date(self):
        new_end = self.cleaned_data["new_end_date"]
        if self.booking is not None and new_end <= self.booking.end_date:
            raise forms.ValidationError("The new return date must be after the current return date.")
        return new_end


class RentalCancellationForm(forms.Form):
    reason = forms.ChoiceField(
        choices=[
            (RentalCancellation.Reason.CUSTOMER_CHANGE_OF_PLAN, "My plans changed"),
            (RentalCancellation.Reason.PROVIDER_UNAVAILABLE, "Provider or vehicle is unavailable"),
            (RentalCancellation.Reason.OTHER, "Other reason"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Reason for cancelling",
    )
    note = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Additional details (optional)"}),
        label="Note (optional)",
    )
