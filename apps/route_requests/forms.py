from django import forms

from apps.locations.models import Place
from .models import RouteRequest


class RouteRequestForm(forms.Form):
    origin = forms.ModelChoiceField(
        queryset=Place.objects.filter(is_active=True).select_related("district").order_by("name"),
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label="Choose origin",
    )
    destination = forms.ModelChoiceField(
        queryset=Place.objects.filter(is_active=True).select_related("district").order_by("name"),
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label="Choose destination",
    )
    travel_date = forms.DateField(widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}))
    preferred_time = forms.TimeField(
        required=False, widget=forms.TimeInput(attrs={"class": "form-control", "type": "time"}), label="Preferred departure time (optional)"
    )
    passengers = forms.IntegerField(
        min_value=1, max_value=10, initial=1, widget=forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 10})
    )
    message = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3, "placeholder": "Anything else providers should know? (optional)"}),
    )

    def clean(self):
        cleaned = super().clean()
        origin, destination = cleaned.get("origin"), cleaned.get("destination")
        if origin and destination and origin.pk == destination.pk:
            self.add_error("destination", "Choose a destination different from the origin.")
        return cleaned


class InterestForm(forms.Form):
    message = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Tell the passenger about your service or planned departure (optional)"}),
        label="Message to the passenger (optional)",
    )
