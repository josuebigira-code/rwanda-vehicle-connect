from django import forms

from .models import Driver, ProviderCredential, ProviderProfile


class DriverForm(forms.ModelForm):
    class Meta:
        model = Driver
        fields = ["full_name", "phone", "licence_number", "licence_expiry", "status", "notes"]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "Driver's full name"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "placeholder": "0788 123 456"}),
            "licence_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "Driving licence number"}),
            "licence_expiry": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "status": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }


class CredentialForm(forms.ModelForm):
    class Meta:
        model = ProviderCredential
        fields = ["credential_type", "title", "document", "document_number", "issued_date", "expiry_date"]
        widgets = {
            "credential_type": forms.Select(attrs={"class": "form-select"}),
            "title": forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. RDB certificate"}),
            "document": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
            "document_number": forms.TextInput(attrs={"class": "form-control"}),
            "issued_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "expiry_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }


class ProviderProfileForm(forms.ModelForm):
    class Meta:
        model = ProviderProfile
        fields = ["category", "business_name", "phone", "email", "district", "sector", "address", "description"]
        widgets = {
            "category": forms.Select(attrs={"class": "form-select"}),
            "business_name": forms.TextInput(attrs={"class": "form-control"}),
            "phone": forms.TextInput(attrs={"class": "form-control"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "district": forms.Select(attrs={"class": "form-select"}),
            "sector": forms.Select(attrs={"class": "form-select"}),
            "address": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sector"].queryset = self.fields["sector"].queryset.select_related("district").order_by("district__name", "name")
        self.fields["sector"].required = False
