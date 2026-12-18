from datetime import date

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from apps.locations.models import District, Place
from apps.rentals.forms import RentalBookingForm
from apps.rentals.services import quote_rental
from .models import SavedVehicle, Vehicle, VehicleCategory
from .services import check_availability, search_vehicles


class VehicleListView(ListView):
    template_name = "vehicles/list.html"
    context_object_name = "vehicles"
    paginate_by = 9

    def get_queryset(self):
        qs, dates = search_vehicles(self.request.GET)
        self.date_info = dates
        return qs

    def get_template_names(self):
        if self.request.headers.get("HX-Request"):
            return ["vehicles/partials/results.html"]
        return [self.template_name]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        params = self.request.GET
        ctx.update(
            {
                "categories": VehicleCategory.objects.filter(is_active=True),
                "districts": District.objects.filter(is_active=True).order_by("name"),
                "filters": params,
                "date_info": getattr(self, "date_info", {}),
                "saved_ids": set(),
                "result_count": ctx["paginator"].count if ctx.get("paginator") else len(ctx["vehicles"]),
            }
        )
        if self.request.user.is_authenticated:
            ctx["saved_ids"] = set(
                SavedVehicle.objects.filter(user=self.request.user).values_list("vehicle_id", flat=True)
            )
        return ctx


class VehicleDetailView(DetailView):
    template_name = "vehicles/detail.html"
    context_object_name = "vehicle"

    def get_queryset(self):
        return (
            Vehicle.objects.select_related("category", "district", "place", "provider", "provider__district", "provider__user")
            .prefetch_related("images", "documents")
            .filter(pk=self.kwargs["pk"])
        )

    def get_object(self, queryset=None):
        vehicle = self.get_queryset().first()
        if vehicle is None:
            raise Http404("Vehicle not found.")
        user = self.request.user
        is_owner = user.is_authenticated and (vehicle.provider.user_id == user.pk or user.is_platform_admin)
        if not vehicle.is_public and not is_owner:
            raise Http404("Vehicle not found.")
        return vehicle

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.reviews.models import Review
        from apps.messaging.forms import StartConversationForm

        vehicle = self.object
        ctx["reviews"] = Review.objects.filter(vehicle=vehicle, is_published=True).select_related("author")[:8]
        ctx["booking_form"] = RentalBookingForm(
            vehicle=vehicle,
            initial={
                "start_date": self.request.GET.get("start_date") or None,
                "end_date": self.request.GET.get("end_date") or None,
            },
        )
        ctx["similar"] = (
            Vehicle.objects.listable()
            .filter(category=vehicle.category)
            .exclude(pk=vehicle.pk)
            .select_related("category", "district", "provider")
            .prefetch_related("images")[:3]
        )
        ctx["is_saved"] = (
            self.request.user.is_authenticated
            and SavedVehicle.objects.filter(user=self.request.user, vehicle=vehicle).exists()
        )
        ctx["today"] = date.today().isoformat()
        return ctx


def availability_check(request, pk):
    """HTMX endpoint: returns availability and a price quote for the chosen dates."""
    vehicle = get_object_or_404(Vehicle.objects.listable().select_related("provider"), pk=pk)
    start_raw = request.GET.get("start_date") or ""
    end_raw = request.GET.get("end_date") or ""
    arrangement = request.GET.get("arrangement") or ""
    context = {"vehicle": vehicle, "available": False, "reason": "", "quote": None, "start_raw": start_raw, "end_raw": end_raw}
    try:
        start = date.fromisoformat(start_raw)
        end = date.fromisoformat(end_raw)
    except ValueError:
        context["reason"] = "Choose both a pickup date and a return date."
        return render(request, "vehicles/partials/availability_result.html", context)

    available, reason = check_availability(vehicle, start, end)
    context["available"] = available
    context["reason"] = reason
    if available:
        if not arrangement:
            arrangement = "self_drive" if vehicle.supports_self_drive else "chauffeur"
        if arrangement == "self_drive" and not vehicle.supports_self_drive:
            context["available"] = False
            context["reason"] = "This vehicle is offered with a chauffeur only."
        elif arrangement == "chauffeur" and not vehicle.supports_chauffeur:
            context["available"] = False
            context["reason"] = "This vehicle is offered for self-drive only."
        else:
            context["quote"] = quote_rental(vehicle, start, end, arrangement)
            context["start_date"] = start
            context["end_date"] = end
            context["arrangement"] = arrangement
    return render(request, "vehicles/partials/availability_result.html", context)


@login_required
@require_POST
def save_toggle(request, pk):
    vehicle = get_object_or_404(Vehicle.objects.listable(), pk=pk)
    saved, created = SavedVehicle.objects.get_or_create(user=request.user, vehicle=vehicle)
    if not created:
        saved.delete()
    is_saved = created
    if request.headers.get("HX-Request"):
        return render(request, "vehicles/partials/save_button.html", {"vehicle": vehicle, "is_saved": is_saved})
    next_url = request.POST.get("next") or vehicle.get_absolute_url()
    return redirect(next_url)


def compare_vehicles(request):
    """Compare up to three vehicles side by side."""
    raw_ids = request.GET.get("ids", "")
    ids = []
    for part in raw_ids.split(","):
        part = part.strip()
        if part.isdigit():
            ids.append(int(part))
    ids = ids[:3]
    vehicles = list(
        Vehicle.objects.listable()
        .filter(pk__in=ids)
        .select_related("category", "district", "provider")
        .prefetch_related("images")
    )
    # Preserve requested order.
    by_pk = {v.pk: v for v in vehicles}
    vehicles = [by_pk[i] for i in ids if i in by_pk]
    return render(request, "vehicles/compare.html", {"vehicles": vehicles})


def availability_calendar(request, pk):
    """Render a simple month calendar marking unavailable dates."""
    import calendar
    from datetime import date, timedelta

    vehicle = get_object_or_404(Vehicle.objects.listable().select_related("provider"), pk=pk)
    today = date.today()
    year = int(request.GET.get("year") or today.year)
    month = int(request.GET.get("month") or today.month)
    if month < 1 or month > 12:
        month = today.month
    cal = calendar.Calendar(firstweekday=0)
    month_days = cal.monthdatescalendar(year, month)

    from apps.rentals.models import RentalBooking

    bookings = RentalBooking.objects.filter(
        vehicle=vehicle,
        status__in=BLOCKING_RENTAL_STATUSES,
    )
    unavailable = set()
    for b in bookings:
        d = b.start_date
        while d < b.end_date:
            unavailable.add(d)
            d += timedelta(days=1)
    for block in vehicle.availability_blocks.all() if hasattr(vehicle, "availability_blocks") else []:
        d = block.start_date
        while d <= block.end_date:
            unavailable.add(d)
            d += timedelta(days=1)

    prev_month = month - 1 or 12
    prev_year = year - 1 if month == 1 else year
    next_month = month + 1 if month < 12 else 1
    next_year = year + 1 if month == 12 else year

    return render(
        request,
        "vehicles/calendar.html",
        {
            "vehicle": vehicle,
            "year": year,
            "month": month,
            "month_name": calendar.month_name[month],
            "weeks": month_days,
            "unavailable": unavailable,
            "today": today,
            "prev_year": prev_year,
            "prev_month": prev_month,
            "next_year": next_year,
            "next_month": next_month,
        },
    )

