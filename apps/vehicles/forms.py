from django import forms

from apps.core.validators import validate_document_file, validate_image_with_pillow
from .models import Vehicle, VehicleAvailability, VehicleDocument, VehicleImage, VehicleInsurance


class VehicleForm(forms.ModelForm):
    daily_price = forms.DecimalField(min_value=1, max_digits=12, decimal_places=0, label="Daily price (RWF)")
    weekly_price = forms.DecimalField(min_value=1, max_digits=12, decimal_places=0, required=False, label="Weekly price (RWF)")
    monthly_price = forms.DecimalField(min_value=1, max_digits=12, decimal_places=0, required=False, label="Monthly price (RWF)")
    chauffeur_daily_fee = forms.DecimalField(min_value=0, max_digits=12, decimal_places=0, required=False, label="Chauffeur fee per day (RWF)")
    deposit_amount = forms.DecimalField(min_value=0, max_digits=12, decimal_places=0, required=False, label="Refundable deposit (RWF)")

    class Meta:
        model = Vehicle
        fields = [
            "category", "make", "model", "year", "registration_number", "color", "seats", "doors",
            "transmission", "fuel_type", "arrangement", "daily_price", "weekly_price", "monthly_price",
            "chauffeur_daily_fee", "deposit_amount", "district", "sector", "place", "pickup_address",
            "description", "features", "instant_booking",
        ]
        widgets = {
            "category": forms.Select(attrs={"class": "form-select"}),
            "make": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Toyota"}),
            "model": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. RAV4"}),
            "year": forms.NumberInput(attrs={"class": "form-control", "placeholder": "e.g. 2021", "min": 1980, "max": 2035}),
            "registration_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. RAD 123 A"}),
            "color": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Silver"}),
            "seats": forms.NumberInput(attrs={"class": "form-control", "min": 1, "max": 80}),
            "doors": forms.NumberInput(attrs={"class": "form-control", "min": 2, "max": 6}),
            "transmission": forms.Select(attrs={"class": "form-select"}),
            "fuel_type": forms.Select(attrs={"class": "form-select"}),
            "arrangement": forms.Select(attrs={"class": "form-select"}),
            "daily_price": forms.NumberInput(attrs={"class": "form-control", "min": 1, "step": 1000, "placeholder": "e.g. 45000"}),
            "weekly_price": forms.NumberInput(attrs={"class": "form-control", "min": 1, "step": 1000}),
            "monthly_price": forms.NumberInput(attrs={"class": "form-control", "min": 1, "step": 1000}),
            "chauffeur_daily_fee": forms.NumberInput(attrs={"class": "form-control", "min": 0, "step": 1000}),
            "deposit_amount": forms.NumberInput(attrs={"class": "form-control", "min": 0, "step": 1000}),
            "district": forms.Select(attrs={"class": "form-select"}),
            "sector": forms.Select(attrs={"class": "form-select"}),
            "place": forms.Select(attrs={"class": "form-select"}),
            "pickup_address": forms.TextInput(attrs={"class": "form-control", "placeholder": "Exact pickup address or landmark"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": "Describe the vehicle, condition and rental terms."}),
            "features": forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Air conditioning, GPS, Child seat, Bluetooth"}),
            "instant_booking": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "instant_booking": "Instant booking (recommended). Uncheck to review each booking manually.",
            "features": "Features (comma-separated)",
            "place": "Nearest town / pickup point",
        }

    def __init__(self, *args, provider=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.provider = provider
        self.fields["sector"].queryset = self.fields["sector"].queryset.select_related("district").order_by("district__name", "name")
        self.fields["place"].queryset = self.fields["place"].queryset.select_related("district").order_by("name")
        self.fields["sector"].required = False
        self.fields["place"].required = False
        self.fields["year"].required = False
        self.fields["doors"].required = False
        for field in ("chauffeur_daily_fee", "deposit_amount"):
            self.fields[field].initial = self.fields[field].initial or 0

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("weekly_price") and cleaned.get("daily_price") and cleaned["weekly_price"] > cleaned["daily_price"] * 7:
            self.add_error("weekly_price", "The weekly price is higher than 7 daily prices. Reduce it or leave it empty.")
        if cleaned.get("monthly_price") and cleaned.get("daily_price") and cleaned["monthly_price"] > cleaned["daily_price"] * 30:
            self.add_error("monthly_price", "The monthly price is higher than 30 daily prices. Reduce it or leave it empty.")
        if cleaned.get("arrangement") in (Vehicle.Arrangement.CHAUFFEUR, Vehicle.Arrangement.BOTH) and not cleaned.get("chauffeur_daily_fee"):
            self.add_error("chauffeur_daily_fee", "Set the daily chauffeur fee for chauffeur-driven rentals.")
        district, sector = cleaned.get("district"), cleaned.get("sector")
        if district and sector and sector.district_id != district.id:
            self.add_error("sector", "Select a sector that belongs to the chosen district.")
        return cleaned

    def save(self, commit=True):
        vehicle = super().save(commit=False)
        if self.provider is not None and vehicle.provider_id is None:
            vehicle.provider = self.provider
        if commit:
            vehicle.save()
        return vehicle


class VehicleImageForm(forms.ModelForm):
    image = forms.ImageField(validators=[validate_image_with_pillow])

    class Meta:
        model = VehicleImage
        fields = ["image", "is_primary", "alt_text"]
        widgets = {
            "image": forms.ClearableFileInput(attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}),
            "is_primary": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "alt_text": forms.TextInput(attrs={"class": "form-control", "placeholder": "Short description (optional)"}),
        }


class VehicleDocumentForm(forms.ModelForm):
    file = forms.FileField(validators=[validate_document_file])

    class Meta:
        model = VehicleDocument
        fields = ["doc_type", "title", "file", "document_number", "expiry_date"]
        widgets = {
            "doc_type": forms.Select(attrs={"class": "form-select"}),
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Insurance 2026"}),
            "file": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
            "document_number": forms.TextInput(attrs={"class": "form-control"}),
            "expiry_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }


class VehicleInsuranceForm(forms.ModelForm):
    class Meta:
        model = VehicleInsurance
        fields = ["vehicle", "insurer", "policy_number", "cover_type", "start_date", "expiry_date", "premium", "document", "notes"]
        widgets = {
            "vehicle": forms.Select(attrs={"class": "form-select"}),
            "insurer": forms.TextInput(attrs={"class": "form-control", "placeholder": "Insurance company"}),
            "policy_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "Policy number"}),
            "cover_type": forms.Select(attrs={"class": "form-select"}),
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "expiry_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "premium": forms.NumberInput(attrs={"class": "form-control", "min": 0, "step": 1000, "placeholder": "Premium in RWF"}),
            "document": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }

    def clean(self):
        cleaned = super().clean()
        start, expiry = cleaned.get("start_date"), cleaned.get("expiry_date")
        if start and expiry and expiry <= start:
            self.add_error("expiry_date", "The expiry date must be after the start date.")
        vehicle, provider = cleaned.get("vehicle"), getattr(self, "provider", None)
        if vehicle and provider and vehicle.provider_id != provider.pk:
            self.add_error("vehicle", "Choose one of your own vehicles.")
        return cleaned


class VehicleAvailabilityForm(forms.ModelForm):
    class Meta:
        model = VehicleAvailability
        fields = ["start_date", "end_date", "reason", "note"]
        widgets = {
            "start_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "end_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "reason": forms.Select(attrs={"class": "form-select"}),
            "note": forms.TextInput(attrs={"class": "form-control", "placeholder": "Optional note"}),
        }

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "The end date must be on or after the start date.")
        return cleaned
