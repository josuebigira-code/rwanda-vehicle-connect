import hmac

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods
from django.utils.decorators import method_decorator
from django.views.generic import TemplateView

from apps.core.decorators import rate_limit
from apps.core.services import record_carbon_offset
from django.utils.text import slugify

from apps.notifications.services import notify_admins
from .forms import ContactForm


class HomeView(TemplateView):
    template_name = "core/home.html"

    def get_context_data(self, **kwargs):
        from apps.locations.models import District, Place
        from apps.providers.models import ProviderProfile
        from apps.shared_transport.models import TransportRoute, TransportTrip
        from apps.vehicles.models import Vehicle, VehicleCategory

        ctx = super().get_context_data(**kwargs)
        from django.utils import timezone

        now = timezone.now()
        ctx["today"] = timezone.localdate().isoformat()
        ctx["categories"] = VehicleCategory.objects.filter(is_active=True).order_by("sort_order", "name")
        ctx["districts"] = District.objects.filter(is_active=True).order_by("name")
        ctx["places"] = Place.objects.filter(is_active=True).select_related("district").order_by("name")
        ctx["featured_vehicles"] = (
            Vehicle.objects.listable()
            .select_related("category", "district", "provider")
            .prefetch_related("images")
            .order_by("-is_featured", "-rating_average", "-created_at")[:6]
        )
        ctx["popular_routes"] = (
            TransportRoute.objects.filter(is_active=True)
            .annotate(upcoming=Count("trips", filter=Q(trips__departure_time__gte=now)))
            .filter(upcoming__gt=0)
            .select_related("origin", "destination")
            .order_by("-upcoming")[:6]
        )
        ctx["trusted_providers"] = (
            ProviderProfile.objects.verified()
            .annotate(vehicle_count=Count("vehicles", distinct=True))
            .order_by("-rating_average", "-rating_count")[:4]
        )
        return ctx


class HowItWorksView(TemplateView):
    template_name = "core/how_it_works.html"


class AboutView(TemplateView):
    template_name = "core/about.html"


class HelpCenterView(TemplateView):
    template_name = "core/help.html"


class TermsView(TemplateView):
    template_name = "core/terms.html"


class PrivacyView(TemplateView):
    template_name = "core/privacy.html"


@method_decorator(rate_limit("contact", limit=20, window_seconds=60), name="post")
class ContactView(TemplateView):
    template_name = "core/contact.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.setdefault("form", ContactForm(initial={"name": getattr(self.request.user, "full_name", "") or "", "email": getattr(self.request.user, "email", "") or ""}))
        return ctx

    def post(self, request, *args, **kwargs):
        form = ContactForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self.get_context_data(form=form))
        from apps.dashboard.models import SupportTicket

        ticket = SupportTicket.objects.create(
            user=request.user if request.user.is_authenticated else None,
            name=form.cleaned_data["name"],
            email=form.cleaned_data["email"],
            subject=form.cleaned_data["subject"],
            category=form.cleaned_data["category"],
            message=form.cleaned_data["message"],
        )
        notify_admins(
            kind="system",
            title=f"New support request: {ticket.subject}",
            body=f"{ticket.name} <{ticket.email}> wrote: {ticket.message[:300]}",
            url=reverse("dashboard:admin_support_detail", args=[ticket.pk]),
        )
        messages.success(
            request,
            "Thank you. Your message was received. Our support team will reply by e-mail.",
        )
        return redirect(f"{reverse('core:contact')}?sent=1")


@login_required
def contact_redirect(request):  # pragma: no cover - convenience
    return redirect("core:contact")


def health(request):
    """Liveness and readiness endpoint for load balancers."""
    from django.db import connection

    database = "ok"
    try:
        connection.ensure_connection()
    except Exception:
        database = "error"
    payload = {"status": "ok" if database == "ok" else "error", "service": "rwanda-vehicle-connect", "database": database}
    return JsonResponse(payload, status=200 if database == "ok" else 503)


def seo_route(request, route_slug):
    """SEO landing page for a route: origin-to-destination."""
    from apps.locations.models import Place
    from apps.shared_transport.models import TransportTrip, TransportRoute
    from django.utils import timezone

    parts = route_slug.split("-to-")
    if len(parts) != 2:
        from django.http import Http404

        raise Http404
    origin_slug, dest_slug = parts

    def find_place(place_slug):
        import re

        places = list(Place.objects.filter(is_active=True))
        for place in places:
            if slugify(place.name) == place_slug:
                return place
        for place in places:
            simplified = slugify(re.sub(r"\(.*?\)", "", place.name))
            if simplified and simplified == place_slug:
                return place
        return None

    origin = find_place(origin_slug)
    destination = find_place(dest_slug)
    if origin is None or destination is None:
        from django.http import Http404

        raise Http404
    route = TransportRoute.objects.filter(origin=origin, destination=destination, is_active=True).first()
    now = timezone.now()
    trips = []
    if route:
        trips = TransportTrip.objects.filter(route=route, departure_time__gte=now).select_related("provider", "vehicle")[:10]
    ctx = {
        "origin": origin,
        "destination": destination,
        "route": route,
        "trips": trips,
        "meta_title": f"{origin.name} to {destination.name} transport — Rwanda Vehicle Connect",
        "meta_description": f"Book seats from {origin.name} to {destination.name}. Compare trips, fares and providers.",
    }
    return render(request, "core/seo_route.html", ctx)


def seo_district(request, district_slug):
    """SEO landing page for a district: vehicles and trips available there."""
    from apps.locations.models import District
    from apps.vehicles.models import Vehicle
    from apps.shared_transport.models import TransportTrip
    from django.utils import timezone

    district = None
    for d in District.objects.filter(is_active=True):
        if slugify(d.name) == district_slug:
            district = d
            break
    if district is None:
        from django.http import Http404

        raise Http404
    vehicles = Vehicle.objects.listable().filter(district=district).select_related("category", "provider")[:12]
    now = timezone.now()
    trips = TransportTrip.objects.filter(route__origin__district=district, departure_time__gte=now).select_related("route", "provider")[:10]
    ctx = {
        "district": district,
        "vehicles": vehicles,
        "trips": trips,
        "meta_title": f"Vehicles and transport in {district.name} District — Rwanda Vehicle Connect",
        "meta_description": f"Find rental vehicles and passenger trips in {district.name} District.",
    }
    return render(request, "core/seo_district.html", ctx)


@login_required
def carbon_offset(request):
    """Record a carbon offset for a trip or rental."""
    target_type = request.GET.get("type") or request.POST.get("type") or "trip"
    target_id = request.GET.get("id") or request.POST.get("id")
    kg = request.GET.get("kg") or request.POST.get("kg") or 0
    if not target_id:
        messages.error(request, "Missing booking reference.")
        return redirect("core:home")
    try:
        kg_val = float(kg)
    except (TypeError, ValueError):
        kg_val = 0.0
    record_carbon_offset(request.user, target_type, target_id, kg_val, 0)
    messages.success(request, "Thank you. Your carbon offset has been recorded.")
    if target_type == "trip":
        try:
            from apps.shared_transport.models import TransportTrip

            trip = TransportTrip.objects.get(pk=target_id)
            return redirect(trip.get_absolute_url())
        except Exception:
            pass
    return redirect("core:home")



@csrf_exempt
@require_http_methods(["GET", "POST"])
def run_scheduled_tasks_view(request):
    """Run maintenance jobs for an external cron. Requires the CRON_SECRET key."""
    secret = getattr(settings, "CRON_SECRET", "")
    if not secret:
        return JsonResponse({"detail": "Not found."}, status=404)
    supplied = request.headers.get("X-Cron-Key") or request.GET.get("key", "")
    if not supplied or not hmac.compare_digest(supplied, secret):
        return JsonResponse({"detail": "Forbidden."}, status=403)
    from apps.core.scheduled import run_scheduled_tasks

    results = run_scheduled_tasks()
    return JsonResponse({"status": "ok", "results": results})


def permission_denied(request, exception=None):
    return render(request, "403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "404.html", status=404)


def server_error(request):
    return render(request, "500.html", status=500)


@login_required
@require_GET
def metrics(request):
    """Basic operational metrics for administrators."""
    if not getattr(request.user, "is_platform_admin", False):
        return JsonResponse({"detail": "Forbidden."}, status=403)
    from django.contrib.auth import get_user_model

    from apps.vehicles.models import Vehicle
    from apps.payments.models import Payment

    User = get_user_model()
    return JsonResponse(
        {
            "users": User.objects.count(),
            "vehicles": Vehicle.objects.count(),
            "payments": Payment.objects.count(),
            "payments_successful": Payment.objects.filter(status=Payment.Status.SUCCESSFUL).count(),
        }
    )
