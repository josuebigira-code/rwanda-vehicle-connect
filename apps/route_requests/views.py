from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from apps.locations.models import Place
from apps.core.decorators import rate_limit
from apps.providers.models import ProviderProfile
from .forms import InterestForm, RouteRequestForm
from .models import RouteRequest, RouteRequestInterest
from .services import RouteRequestError, close_route_request, create_route_request, express_interest


@login_required
@rate_limit("route_requests", limit=20, window_seconds=60)
def create_request(request):
    form = RouteRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            route_request = create_route_request(
                customer=request.user,
                origin=form.cleaned_data["origin"],
                destination=form.cleaned_data["destination"],
                travel_date=form.cleaned_data["travel_date"],
                preferred_time=form.cleaned_data.get("preferred_time"),
                passengers=form.cleaned_data["passengers"],
                message=form.cleaned_data.get("message", ""),
            )
        except RouteRequestError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                "Your route request was posted. This is a request, not a confirmed booking. "
                "Providers may publish a trip that you can then book and pay for.",
            )
            return redirect("route_requests:detail", pk=route_request.pk)
    return render(request, "route_requests/create.html", {"form": form, "today": timezone.localdate().isoformat()})


class RouteRequestDetailView(LoginRequiredMixin, DetailView):
    template_name = "route_requests/detail.html"
    context_object_name = "route_request"

    def get_object(self, queryset=None):
        route_request = get_object_or_404(
            RouteRequest.objects.select_related("customer", "origin", "origin__district", "destination", "destination__district"),
            pk=self.kwargs["pk"],
        )
        user = self.request.user
        provider_profile = getattr(user, "provider_profile", None)
        is_interested_provider = bool(
            provider_profile and route_request.interests.filter(provider=provider_profile).exists()
        )
        if not (user.is_platform_admin or user.pk == route_request.customer_id or is_interested_provider):
            # Verified providers can view open requests (demand board).
            if not (provider_profile and provider_profile.is_verified):
                raise Http404("Request not found.")
        return route_request

    def get_context_data(self, **kwargs):
        from apps.shared_transport.models import TransportTrip

        ctx = super().get_context_data(**kwargs)
        route_request = self.object
        user = self.request.user
        provider_profile = getattr(user, "provider_profile", None)
        ctx["is_customer"] = user.pk == route_request.customer_id
        ctx["is_interested_provider"] = bool(
            provider_profile and route_request.interests.filter(provider=provider_profile).exists()
        )
        ctx["interests"] = route_request.interests.select_related("provider").order_by("-created_at")
        ctx["interest_form"] = InterestForm()
        ctx["can_express_interest"] = bool(provider_profile and provider_profile.is_verified)
        ctx["provider_interest_count"] = route_request.interests.count()
        ctx["matching_trips"] = []
        if route_request.status == RouteRequest.Status.OPEN:
            day_start = timezone.make_aware(timezone.datetime.combine(route_request.travel_date, timezone.datetime.min.time()))
            ctx["matching_trips"] = (
                TransportTrip.objects.bookable()
                .filter(route__origin=route_request.origin, route__destination=route_request.destination,
                        departure_time__date=route_request.travel_date)
                .select_related("route", "provider", "vehicle")
            )
        return ctx


@login_required
@require_POST
@rate_limit("route_requests", limit=30, window_seconds=60)
def express_interest_view(request, pk):
    route_request = get_object_or_404(RouteRequest.objects.select_related("customer"), pk=pk)
    provider_profile = getattr(request.user, "provider_profile", None)
    if provider_profile is None:
        messages.error(request, "Only provider accounts can respond to route requests.")
        return redirect("route_requests:detail", pk=pk)
    form = InterestForm(request.POST)
    try:
        express_interest(route_request, provider_profile, form.cleaned_data.get("message", "") if form.is_valid() else request.POST.get("message", ""))
        if route_request.status == RouteRequest.Status.OPEN:
            from apps.notifications.services import notify_admins

            notify_admins(
                kind="system",
                title=f"Provider interest: {route_request.origin.name} → {route_request.destination.name}",
                body=f"{provider_profile.display_name} can serve route request #{route_request.pk} for {route_request.travel_date}.",
                url=reverse("route_requests:detail", args=[route_request.pk]),
                email=False,
            )
        messages.success(
            request,
            "Thank you. The passenger was notified. Publish a scheduled trip so passengers can book and pay.",
        )
    except RouteRequestError as exc:
        messages.error(request, str(exc))
    return redirect("route_requests:detail", pk=pk)


@login_required
@require_POST
@rate_limit("route_requests", limit=30, window_seconds=60)
def close_request(request, pk):
    route_request = get_object_or_404(RouteRequest, pk=pk)
    try:
        close_route_request(route_request, request.user)
        messages.success(request, "The route request was closed.")
    except RouteRequestError as exc:
        messages.error(request, str(exc))
    return redirect("route_requests:detail", pk=pk)


class ProviderDemandView(LoginRequiredMixin, ListView):
    """Verified providers see open route demand to decide whether to publish a trip."""

    template_name = "route_requests/demand.html"
    context_object_name = "requests"
    paginate_by = 20

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            provider_profile = getattr(request.user, "provider_profile", None)
            if not (provider_profile and provider_profile.is_verified) and not request.user.is_platform_admin:
                messages.info(request, "Route demand is visible to verified providers only.")
                return redirect("dashboard:provider_home")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        qs = (
            RouteRequest.objects.filter(status=RouteRequest.Status.OPEN, travel_date__gte=timezone.localdate())
            .select_related("origin", "origin__district", "destination", "destination__district")
            .annotate()
        )
        origin = self.request.GET.get("origin", "")
        destination = self.request.GET.get("destination", "")
        if origin:
            qs = qs.filter(origin_id=origin if str(origin).isdigit() else 0)
        if destination:
            qs = qs.filter(destination_id=destination if str(destination).isdigit() else 0)
        return qs.order_by("travel_date")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["dashboard_role"] = "provider"
        provider_profile = getattr(self.request.user, "provider_profile", None)
        interested_ids = set(
            RouteRequestInterest.objects.filter(provider=provider_profile).values_list("route_request_id", flat=True)
        ) if provider_profile else set()
        ctx["interested_ids"] = interested_ids
        ctx["places"] = Place.objects.filter(is_active=True).order_by("name")
        ctx["params"] = self.request.GET
        return ctx
