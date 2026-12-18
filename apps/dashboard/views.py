"""Dashboard dispatcher and shared account settings."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect


@login_required
def home(request):
    """Send each user to the dashboard that matches their capabilities."""
    user = request.user
    if user.is_platform_admin:
        return redirect("dashboard:admin_home")
    if hasattr(user, "provider_profile"):
        return redirect("dashboard:provider_home")
    return redirect("dashboard:customer_home")
