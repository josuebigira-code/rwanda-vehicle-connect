from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.generic import DetailView, ListView

from apps.locations.models import District
from .models import ProviderProfile


class ProviderDirectoryView(ListView):
    template_name = "providers/directory.html"
    context_object_name = "providers"
    paginate_by = 12

    def get_queryset(self):
        qs = (
            ProviderProfile.objects.verified()
            .select_related("district", "user")
            .annotate(vehicle_count=Count("vehicles", filter=Q(vehicles__status="active"), distinct=True))
            .order_by("-rating_average", "-rating_count", "business_name", "user__full_name")
        )
        params = self.request.GET
        q = params.get("q", "").strip()
        category = params.get("category", "")
        district = params.get("district", "")
        if q:
            qs = qs.filter(
                Q(business_name__icontains=q) | Q(user__full_name__icontains=q) | Q(address__icontains=q)
            )
        if category:
            qs = qs.filter(category=category)
        if district:
            qs = qs.filter(district_id=district if str(district).isdigit() else 0)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["categories"] = ProviderProfile.Category.choices
        ctx["districts"] = District.objects.filter(is_active=True).order_by("name")
        ctx["filters"] = self.request.GET
        return ctx


class ProviderDetailView(DetailView):
    template_name = "providers/detail.html"
    context_object_name = "provider"

    def get_queryset(self):
        return ProviderProfile.objects.verified().select_related("district", "user")

    def get_context_data(self, **kwargs):
        from apps.reviews.models import Review
        from apps.shared_transport.models import TransportTrip
        from apps.vehicles.models import Vehicle

        ctx = super().get_context_data(**kwargs)
        provider = self.object
        ctx["vehicles"] = (
            Vehicle.objects.listable().filter(provider=provider).select_related("category", "district").prefetch_related("images")[:6]
        )
        now = timezone.now()
        ctx["upcoming_trips"] = (
            TransportTrip.objects.filter(provider=provider, departure_time__gte=now)
            .bookable()
            .select_related("route", "route__origin", "route__destination", "vehicle")
            .order_by("departure_time")[:6]
        )
        ctx["reviews"] = Review.objects.filter(provider=provider, is_published=True).select_related("author")[:10]
        return ctx


def provider_public_reviews(request, slug):  # pragma: no cover - simple view
    provider = get_object_or_404(ProviderProfile.objects.verified(), slug=slug)
    from apps.reviews.models import Review

    reviews = Review.objects.filter(provider=provider, is_published=True).select_related("author", "vehicle")
    return render(request, "providers/reviews.html", {"provider": provider, "reviews": reviews})
