from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


def provider_required(view):
    """Require an authenticated user with a provider profile."""

    @wraps(view)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not hasattr(request.user, "provider_profile"):
            messages.info(request, "You need a provider account to open that page.")
            return redirect("dashboard:home")
        return view(request, *args, **kwargs)

    return _wrapped


def admin_required(view):
    """Require a platform administrator (staff, superuser or role=admin)."""

    @wraps(view)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_platform_admin:
            raise PermissionDenied("Administrator access is required.")
        return view(request, *args, **kwargs)

    return _wrapped
