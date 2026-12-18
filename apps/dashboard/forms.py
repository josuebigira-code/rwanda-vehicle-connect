from django import forms

from apps.accounts.models import Role, User
from apps.core.models import PlatformSetting
from apps.payments.models import Payment
from apps.shared_transport.models import TransportTrip
from apps.subscriptions.models import SubscriptionPlan
from apps.vehicles.models import VehicleCategory
from .models import SupportTicket


class RefundForm(forms.Form):
    amount = forms.DecimalField(min_value=1, max_digits=12, decimal_places=0, widget=forms.NumberInput(attrs={"class": "form-control", "step": 100}))
    reason = forms.CharField(max_length=255, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Why are you refunding this payment?"}))


class SupportTicketResponseForm(forms.ModelForm):
    class Meta:
        model = SupportTicket
        fields = ["admin_response", "status"]
        widgets = {
            "admin_response": forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": "Reply to the customer"}),
            "status": forms.Select(attrs={"class": "form-select"}),
        }


class PlatformSettingForm(forms.ModelForm):
    class Meta:
        model = PlatformSetting
        fields = ["label", "value", "value_type", "description", "is_public"]
        widgets = {
            "label": forms.TextInput(attrs={"class": "form-control"}),
            "value": forms.TextInput(attrs={"class": "form-control"}),
            "value_type": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "is_public": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class PlanForm(forms.ModelForm):
    class Meta:
        model = SubscriptionPlan
        fields = [
            "name", "slug", "description", "price", "billing_period", "duration_days", "features",
            "max_vehicles", "max_trips_per_month", "commission_discount_percent", "is_active", "sort_order",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "slug": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "price": forms.NumberInput(attrs={"class": "form-control", "step": 500}),
            "billing_period": forms.Select(attrs={"class": "form-select"}),
            "duration_days": forms.NumberInput(attrs={"class": "form-control"}),
            "features": forms.Textarea(attrs={"class": "form-control", "rows": 4, "placeholder": '["Feature one", "Feature two"]'}),
            "max_vehicles": forms.NumberInput(attrs={"class": "form-control"}),
            "max_trips_per_month": forms.NumberInput(attrs={"class": "form-control"}),
            "commission_discount_percent": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control"}),
        }
        help_texts = {
            "features": "Enter a JSON list, for example [\"Up to 10 vehicles\", \"Priority support\"].",
            "max_vehicles": "Leave empty for unlimited.",
            "max_trips_per_month": "Leave empty for unlimited.",
        }


class CategoryForm(forms.ModelForm):
    class Meta:
        model = VehicleCategory
        fields = ["name", "slug", "icon", "description", "sort_order", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "slug": forms.TextInput(attrs={"class": "form-control"}),
            "icon": forms.TextInput(attrs={"class": "form-control", "placeholder": "bi-car-front"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "sort_order": forms.NumberInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class SubscribeForm(forms.Form):
    plan = forms.ModelChoiceField(
        queryset=SubscriptionPlan.objects.filter(is_active=True),
        widget=forms.RadioSelect(attrs={"class": "form-check-input"}),
        empty_label=None,
    )
    method = forms.ChoiceField(
        choices=[(Payment.Method.MTN_MOMO, "MTN Mobile Money"), (Payment.Method.AIRTEL_MONEY, "Airtel Money")],
        widget=forms.Select(attrs={"class": "form-select"}),
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["plan"].label_from_instance = lambda p: f"{p.name} — RWF {p.price:,.0f}"


class TripCancelForm(forms.Form):
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 2, "placeholder": "Reason shown to passengers"}),
        label="Reason",
    )
