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
from apps.core.services import log_audit
from apps.notifications.services import notify
from .forms import (
    CustomerRegistrationForm,
    EmailAuthenticationForm,
    IdentityVerificationForm,
    ProfileForm,
    ProviderRegistrationForm,
)
from .models import IdentityVerification
from .services import clear_login_failures, is_login_blocked, record_login_failure


def register_choice(request):
    return render(request, "accounts/register_choice.html")


@rate_limit("register", limit=20, window_seconds=60)
def register_customer(request):
    if request.user.is_authenticated:
        return redirect("dashboard:home")
    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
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
            login(request, user)
            log_audit(user, "account.login", target=user, request=request)
            next_url = request.POST.get("next") or request.GET.get("next")
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return redirect("dashboard:home")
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
        return redirect("accounts:profile")
    from .models import LoyaltyAccount

    loyalty_account = LoyaltyAccount.objects.filter(user=request.user).first()
    return render(request, "accounts/profile.html", {"form": form, "loyalty_account": loyalty_account})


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
    email_template_name = "accounts/emails/password_reset.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    success_url = reverse_lazy("accounts:password_reset_done")


class AccountPasswordResetDoneView(PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class AccountPasswordResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")


class AccountPasswordResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"
