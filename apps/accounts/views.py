from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LogoutView,
    PasswordChangeDoneView,
    PasswordChangeView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme

from apps.core.decorators import rate_limit
import base64
import io

from django.conf import settings
from apps.core.services import log_audit
from apps.notifications.services import notify
from .forms import (
    AccountPasswordResetForm,
    AccountSetPasswordForm,
    CustomerRegistrationForm,
    EmailAuthenticationForm,
    IdentityVerificationForm,
    ProfileForm,
    ProviderRegistrationForm,
)
from .models import IdentityVerification
from .services import (
    clear_login_failures,
    confirm_totp_device,
    create_totp_device,
    disable_2fa,
    is_login_blocked,
    record_login_failure,
    user_has_2fa,
    verify_totp_code,
)


def _apply_preferred_language(request, user, response, clear_if_empty=False):
    """Store the user's preferred language in the language cookie."""
    lang = getattr(getattr(user, "profile", None), "preferred_language", "")
    if lang:
        response.set_cookie(
            settings.LANGUAGE_COOKIE_NAME,
            lang,
            max_age=getattr(settings, "LANGUAGE_COOKIE_AGE", 365 * 24 * 60 * 60),
            samesite="Lax",
        )
    elif clear_if_empty:
        response.delete_cookie(settings.LANGUAGE_COOKIE_NAME)
    return response


def register_choice(request):
    return render(request, "accounts/register_choice.html")


@rate_limit("register", limit=20, window_seconds=60)
def register_customer(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        ref_code = request.POST.get("ref") or request.GET.get("ref") or ""
        if ref_code:
            try:
                from .services import apply_referral_code

                apply_referral_code(user, ref_code)
            except Exception:
                pass
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        log_audit(user, "account.registered", target=user, description="Customer account created", request=request)
        notify(
            user,
            kind="account",
            title="Welcome to Rwanda Vehicle Connect",
            body="Your account is ready. Search vehicles to rent or book a seat on a scheduled trip.",
            url=reverse("dashboard:customer_home"),
        )
        messages.success(request, "Your customer account is ready.")
        return redirect("dashboard:customer_home")
    return render(request, "accounts/register_customer.html", {"form": form})


@rate_limit("register", limit=20, window_seconds=60)
def register_provider(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = ProviderRegistrationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        log_audit(user, "provider.registered", target=user.provider_profile, description="Provider application created", request=request)
        messages.success(
            request,
            "Your provider account was created. Your documents are now pending review.",
        )
        return redirect("dashboard:provider_home")
    return render(request, "accounts/register_provider.html", {"form": form})


@rate_limit("login", limit=30, window_seconds=60)
def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = EmailAuthenticationForm(request, data=request.POST or None)
    if request.method == "POST":
        email = request.POST.get("username", "")
        if is_login_blocked(request, email):
            form.add_error(None, "Too many failed sign-in attempts. Wait 15 minutes and try again.")
        elif form.is_valid():
            user = form.get_user()
            clear_login_failures(request, email)
            if user_has_2fa(user):
                request.session["pending_2fa_user_id"] = user.pk
                request.session["pending_2fa_next"] = request.POST.get("next") or request.GET.get("next") or ""
                return redirect("accounts:two_factor_verify")
            login(request, user)
            log_audit(user, "account.login", target=user, request=request)
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                response = redirect(next_url)
            else:
                response = redirect("dashboard:home")
            return _apply_preferred_language(request, user, response)
        else:
            record_login_failure(request, email)
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


class AccountLogoutView(LogoutView):
    next_page = reverse_lazy("core:home")


@login_required
def profile_view(request):
    form = ProfileForm(request.POST or None, instance=request.user.profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your profile was updated.")
        return _apply_preferred_language(request, request.user, redirect("accounts:profile"), clear_if_empty=True)
    from .models import LoyaltyAccount
    from .services import generate_referral_code

    loyalty_account = LoyaltyAccount.objects.filter(user=request.user).first()
    try:
        referral_code = generate_referral_code(request.user)
    except Exception:
        referral_code = getattr(loyalty_account, "referral_code", "") if loyalty_account else ""
    referral_link = ""
    if referral_code:
        referral_link = request.build_absolute_uri(reverse("accounts:register_customer")) + f"?ref={referral_code}"
    return render(
        request,
        "accounts/profile.html",
        {"form": form, "loyalty_account": loyalty_account, "referral_code": referral_code, "referral_link": referral_link},
    )


@login_required
def identity_verification(request):
    form = IdentityVerificationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        record = form.save(commit=False)
        record.user = request.user
        record.status = IdentityVerification.Status.PENDING
        record.save()
        log_audit(request.user, "identity.submitted", target=record, description=record.document_type, request=request)
        from apps.notifications.services import notify_admins

        notify_admins(
            kind="account",
            title=f"Identity document from {request.user.full_name or request.user.email}",
            body=f"{record.get_document_type_display()} uploaded for review.",
            url=reverse("accounts:identity_verification"),
        )
        messages.success(request, "Your document was uploaded. Our team will review it. Documents stay private.")
        return redirect("accounts:identity_verification")
    records = request.user.identity_verifications.all()
    return render(
        request,
        "accounts/identity_verification.html",
        {"form": form, "records": records},
    )


class AccountPasswordChangeView(PasswordChangeView):
    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:password_change_done")


class AccountPasswordChangeDoneView(PasswordChangeDoneView):
    template_name = "accounts/password_change_done.html"


class AccountPasswordResetView(PasswordResetView):
    template_name = "accounts/password_reset.html"
    form_class = AccountPasswordResetForm
    email_template_name = "accounts/emails/password_reset.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")


class AccountPasswordResetDoneView(PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class AccountPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = AccountSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")


class AccountPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


def two_factor_verify(request):
    """Finish sign-in for accounts that have two-factor authentication enabled."""
    user_id = request.session.get("pending_2fa_user_id")
    if not user_id:
        return redirect("accounts:login")
    from django.contrib.auth import get_user_model

    User = get_user_model()
    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        request.session.pop("pending_2fa_user_id", None)
        return redirect("accounts:login")

    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        device = None
        from django_otp.plugins.otp_totp.models import TOTPDevice

        device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
        if device is not None and device.verify_token(code):
            request.session.pop("pending_2fa_user_id", None)
            next_url = request.session.pop("pending_2fa_next", "")
            login(request, user)
            user.otp_device = device
            from django_otp import login as otp_login

            otp_login(request, device)
            log_audit(user, "account.login_2fa", target=user, request=request)
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                response = redirect(next_url)
            else:
                response = redirect("dashboard:home")
            return _apply_preferred_language(request, user, response)
        messages.error(request, "That code is not valid. Try again.")

    return render(request, "accounts/two_factor_verify.html", {"user": user})


@login_required
def two_factor_setup(request):
    """Enrol the current user in TOTP two-factor authentication."""
    if request.method == "POST" and request.POST.get("action") == "disable":
        disable_2fa(request.user)
        messages.success(request, "Two-factor authentication was turned off.")
        return redirect("accounts:two_factor_setup")

    # Reuse an unconfirmed device or create a new one.
    from django_otp.plugins.otp_totp.models import TOTPDevice

    device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if device is None and not user_has_2fa(request.user):
        device = create_totp_device(request.user)

    confirmed_device = TOTPDevice.objects.filter(user=request.user, confirmed=True).first()

    qr_data = ""
    secret = ""
    if device is not None and not device.confirmed:
        secret = device.key
        try:
            import qrcode

            img = qrcode.make(device.config_url)
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            qr_data = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
        except Exception:
            qr_data = ""

    if request.method == "POST" and request.POST.get("action") == "confirm":
        code = (request.POST.get("code") or "").strip()
        device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
        if device is not None and confirm_totp_device(device, code):
            messages.success(request, "Two-factor authentication is now enabled.")
            return redirect("accounts:two_factor_setup")
        messages.error(request, "That code is not valid. Try again.")

    return render(
        request,
        "accounts/two_factor_setup.html",
        {
            "device": device,
            "confirmed_device": confirmed_device,
            "qr_data": qr_data,
            "secret": secret,
            "has_2fa": user_has_2fa(request.user),
        },
    )


@login_required
def two_factor_disable(request):
    if request.method == "POST":
        disable_2fa(request.user)
        messages.success(request, "Two-factor authentication was turned off.")
    return redirect("accounts:two_factor_setup")
