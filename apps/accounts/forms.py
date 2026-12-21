from django import forms
from django.conf import settings
from django.contrib.auth import password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm, SetPasswordForm
from django.core.exceptions import ValidationError

from apps.core.validators import normalize_rwanda_phone, validate_document_file
from apps.locations.models import District, Sector
from apps.providers.models import ProviderCredential, ProviderProfile
from .models import IdentityVerification, Role, User, UserProfile

PHONE_WIDGET = forms.TextInput(attrs={"class": "form-control", "placeholder": "0788 123 456", "inputmode": "tel"})


class BaseRegistrationForm(forms.Form):
    """Plain form (not ModelForm) because the project uses a custom user model."""

    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text=password_validation.password_validators_help_text_html(),
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password"}),
        help_text="Enter the same password again to confirm it.",
    )
    full_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Your full name", "autocomplete": "name"}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": "form-control", "placeholder": "you@example.com", "autocomplete": "email"})
    )
    phone = forms.CharField(max_length=20, widget=PHONE_WIDGET, label="Phone number")
    district = forms.ModelChoiceField(
        queryset=District.objects.filter(is_active=True).order_by("name"),
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label="Select your district",
    )
    sector = forms.ModelChoiceField(
        queryset=Sector.objects.none(),
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        empty_label="Select your sector (optional)",
    )
    accept_terms = forms.BooleanField(
        label="I agree to the Terms and Conditions and the Privacy Policy",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "district" in self.data:
            try:
                district_id = int(self.data.get("district"))
                self.fields["sector"].queryset = Sector.objects.filter(district_id=district_id).order_by("name")
            except (TypeError, ValueError):
                pass
        else:
            self.fields["sector"].queryset = Sector.objects.select_related("district").order_by("district__name", "name")

    def clean_password2(self):
        password1 = self.cleaned_data.get("password1")
        password2 = self.cleaned_data.get("password2")
        if password1 and password2 and password1 != password2:
            raise ValidationError("The two password fields did not match.")
        if password2:
            candidate = User(
                email=self.cleaned_data.get("email", ""),
                full_name=self.cleaned_data.get("full_name", ""),
                phone=self.cleaned_data.get("phone") or None,
            )
            password_validation.validate_password(password2, candidate)
        return password2

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this e-mail already exists.")
        return email

    def clean_phone(self):
        phone = normalize_rwanda_phone(self.cleaned_data["phone"])
        if User.objects.filter(phone=phone).exists():
            raise forms.ValidationError("An account with this phone number already exists.")
        return phone

    def clean(self):
        cleaned = super().clean()
        district, sector = cleaned.get("district"), cleaned.get("sector")
        if district and sector and sector.district_id != district.id:
            self.add_error("sector", "Select a sector that belongs to the chosen district.")
        return cleaned

    def _create_user(self, role):
        user = User.objects.create_user(
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            full_name=self.cleaned_data["full_name"].strip(),
            phone=self.cleaned_data["phone"],
            role=role,
        )
        profile = user.profile
        profile.district = self.cleaned_data["district"]
        profile.sector = self.cleaned_data.get("sector")
        profile.save()
        return user


class CustomerRegistrationForm(BaseRegistrationForm):
    """Open a customer account."""

    def save(self, commit=True):
        return self._create_user(Role.CUSTOMER)


class ProviderRegistrationForm(BaseRegistrationForm):
    """Register a provider (individual owner, rental business, transport company...)."""

    provider_category = forms.ChoiceField(
        choices=ProviderProfile.Category.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="What kind of provider are you?",
    )
    business_name = forms.CharField(
        max_length=150,
        required=False,
        label="Business name (if applicable)",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "e.g. Kigali Wheels Ltd"}),
    )
    address = forms.CharField(
        max_length=255,
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Street, sector, landmark"}),
    )
    id_document_type = forms.ChoiceField(
        choices=[
            (ProviderCredential.Type.NATIONAL_ID, "National ID / Passport"),
            (ProviderCredential.Type.DRIVER_LICENCE, "Driving licence"),
        ],
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Identification document",
    )
    id_document_number = forms.CharField(
        max_length=60, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Document number"})
    )
    id_document = forms.FileField(
        validators=[validate_document_file],
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
        help_text="PDF, JPG or PNG. Maximum 5 MB. Kept private.",
    )
    business_document_type = forms.ChoiceField(
        choices=[
            (ProviderCredential.Type.BUSINESS_REGISTRATION, "Business registration certificate (RDB)"),
            (ProviderCredential.Type.TRANSPORT_LICENSE, "Passenger transport licence (RURA)"),
            (ProviderCredential.Type.TAX_CLEARANCE, "Tax clearance certificate"),
            (ProviderCredential.Type.OTHER, "Other licence"),
        ],
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
        label="Business or transport licence (optional for individuals)",
    )
    business_document_number = forms.CharField(
        max_length=60, required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Licence number"})
    )
    business_document = forms.FileField(
        required=False,
        validators=[validate_document_file],
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
        help_text="Upload if you provide paid transport or operate as a business.",
    )
    licence_expiry_date = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        label="Licence expiry date (if any)",
    )

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("provider_category")
        needs_licence = category in (
            ProviderProfile.Category.PRIVATE_TRANSPORT,
            ProviderProfile.Category.TRANSPORT_COMPANY,
            ProviderProfile.Category.RENTAL_BUSINESS,
            ProviderProfile.Category.TOUR_TRAVEL,
        )
        if needs_licence and not cleaned.get("business_document"):
            self.add_error(
                "business_document",
                "A business or transport licence document is required for this provider category.",
            )
        return cleaned

    def save(self, commit=True):
        user = self._create_user(Role.PROVIDER)
        provider = ProviderProfile.objects.create(
            user=user,
            category=self.cleaned_data["provider_category"],
            business_name=self.cleaned_data.get("business_name", "").strip(),
            phone=self.cleaned_data["phone"],
            email=self.cleaned_data["email"],
            district=self.cleaned_data["district"],
            sector=self.cleaned_data.get("sector"),
            address=self.cleaned_data["address"],
        )
        ProviderCredential.objects.create(
            provider=provider,
            credential_type=self.cleaned_data["id_document_type"],
            title=self.get_document_title(self.cleaned_data["id_document_type"]),
            document=self.cleaned_data["id_document"],
            document_number=self.cleaned_data["id_document_number"],
        )
        if self.cleaned_data.get("business_document"):
            doc_type = self.cleaned_data.get("business_document_type") or ProviderCredential.Type.OTHER
            ProviderCredential.objects.create(
                provider=provider,
                credential_type=doc_type,
                title=self.get_document_title(doc_type),
                document=self.cleaned_data["business_document"],
                document_number=self.cleaned_data.get("business_document_number", ""),
                expiry_date=self.cleaned_data.get("licence_expiry_date") or None,
            )
        from apps.notifications.services import notify

        notify(
            user,
            kind="provider_verification",
            title="Provider application received",
            body="Your provider account was created. Our team will review your documents. "
            "You can add vehicles while you wait, but they stay hidden until you are verified.",
            url="/dashboard/provider/",
        )
        return user

    @staticmethod
    def get_document_title(doc_type):
        return dict(ProviderCredential.Type.choices).get(doc_type, "Document")


class EmailAuthenticationForm(AuthenticationForm):
    username = forms.EmailField(
        label="E-mail address",
        widget=forms.EmailInput(attrs={"class": "form-control", "autocomplete": "email", "autofocus": True, "placeholder": "you@example.com"}),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "current-password", "placeholder": "Your password"}),
    )


class IdentityVerificationForm(forms.ModelForm):
    class Meta:
        model = IdentityVerification
        fields = ["document_type", "document_number", "document_file", "expiry_date"]
        widgets = {
            "document_type": forms.Select(attrs={"class": "form-select"}),
            "document_number": forms.TextInput(attrs={"class": "form-control", "placeholder": "Document number"}),
            "document_file": forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".pdf,.jpg,.jpeg,.png"}),
            "expiry_date": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
        }

    def clean_document_file(self):
        upload = self.cleaned_data.get("document_file")
        if upload and hasattr(upload, "size"):
            validate_document_file(upload)
        return upload


class ProfileForm(forms.ModelForm):
    full_name = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "form-control"}))
    phone = forms.CharField(max_length=20, required=False, widget=PHONE_WIDGET)
    preferred_language = forms.ChoiceField(required=False, widget=forms.Select(attrs={"class": "form-select"}))

    class Meta:
        model = UserProfile
        fields = ["district", "sector", "address", "date_of_birth", "preferred_language"]
        widgets = {
            "district": forms.Select(attrs={"class": "form-select"}),
            "sector": forms.Select(attrs={"class": "form-select"}),
            "address": forms.TextInput(attrs={"class": "form-control", "placeholder": "Street, sector, landmark"}),
            "date_of_birth": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "preferred_language": forms.Select(attrs={"class": "form-select"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = self.instance.user
        self.fields["full_name"].initial = self.user.full_name
        self.fields["phone"].initial = self.user.phone
        self.fields["district"].queryset = District.objects.filter(is_active=True).order_by("name")
        self.fields["sector"].queryset = Sector.objects.all().order_by("name")
        self.fields["sector"].required = False
        self.fields["district"].required = False
        self.fields["preferred_language"].choices = [("", "Use site default")] + list(settings.LANGUAGES)
        self.fields["preferred_language"].required = False

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        if not phone:
            return ""
        phone = normalize_rwanda_phone(phone)
        if User.objects.filter(phone=phone).exclude(pk=self.user.pk).exists():
            raise forms.ValidationError("Another account already uses this phone number.")
        return phone

    def save(self, commit=True):
        profile = super().save(commit=False)
        self.user.full_name = self.cleaned_data["full_name"].strip()
        self.user.phone = self.cleaned_data["phone"] or None
        if commit:
            self.user.save(update_fields=["full_name", "phone"])
            profile.save()
        return profile


class AccountPasswordResetForm(PasswordResetForm):
    """PasswordResetForm with styled widgets."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs.update(
            {"class": "form-control", "placeholder": "you@example.com", "autocomplete": "email"}
        )


class AccountSetPasswordForm(SetPasswordForm):
    """SetPasswordForm with styled widgets."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("new_password1", "new_password2"):
            self.fields[name].widget.attrs.update(
                {"class": "form-control", "autocomplete": "new-password"}
            )
