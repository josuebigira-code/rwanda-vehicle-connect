"""Vehicle services: pricing sync, availability checks, publishing rules."""
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Q

from apps.providers.services import compliance_issues
from .models import Vehicle, VehicleAvailability, VehiclePrice, VehicleMaintenance

# Statuses that reserve a vehicle. Kept in sync with rentals.models.RentalBooking.
BLOCKING_RENTAL_STATUSES = ("pending_approval", "awaiting_payment", "confirmed", "in_progress")


def set_vehicle_pricing(vehicle: Vehicle, *, daily, weekly=None, monthly=None):
    """Keep vehicle price fields and canonical VehiclePrice rows in sync."""
    daily = Decimal(str(daily))
    weekly = Decimal(str(weekly)) if weekly not in (None, "") else None
    monthly = Decimal(str(monthly)) if monthly not in (None, "") else None
    vehicle.daily_price = daily
    vehicle.weekly_price = weekly
    vehicle.monthly_price = monthly
    vehicle.save(update_fields=["daily_price", "weekly_price", "monthly_price", "updated_at"])
    with transaction.atomic():
        VehiclePrice.objects.update_or_create(vehicle=vehicle, period=VehiclePrice.Period.DAILY, defaults={"amount": daily})
        for period, amount in ((VehiclePrice.Period.WEEKLY, weekly), (VehiclePrice.Period.MONTHLY, monthly)):
            if amount is None or amount <= 0:
                VehiclePrice.objects.filter(vehicle=vehicle, period=period).delete()
            else:
                VehiclePrice.objects.update_or_create(vehicle=vehicle, period=period, defaults={"amount": amount})


def check_availability(vehicle: Vehicle, start_date: date, end_date: date, exclude_booking_id=None):
    """Return (is_available, reason) for the half-open period [start_date, end_date)."""
    from apps.rentals.models import RentalBooking

    if not start_date or not end_date:
        return False, "Choose both a pickup and a return date."
    if end_date <= start_date:
        return False, "The return date must be after the pickup date."
    if start_date < date.today():
        return False, "The pickup date cannot be in the past."
    if vehicle.status != Vehicle.Status.ACTIVE or not vehicle.is_public:
        return False, "This vehicle is not open for booking."

    bookings = RentalBooking.objects.filter(
        vehicle=vehicle,
        status__in=BLOCKING_RENTAL_STATUSES,
        start_date__lt=end_date,
        end_date__gt=start_date,
    )
    if exclude_booking_id:
        bookings = bookings.exclude(pk=exclude_booking_id)
    if bookings.exists():
        return False, "The vehicle is already booked for some of the selected dates."

    # Blocks are inclusive on both ends: a block ending on D blocks a pickup on D.
    blocks = VehicleAvailability.objects.filter(vehicle=vehicle, start_date__lt=end_date, end_date__gte=start_date)
    if blocks.exists():
        return False, "The provider marked the vehicle as unavailable on some of the selected dates."

    maintenance = VehicleMaintenance.objects.filter(
        vehicle=vehicle,
        blocks_availability=True,
        status__in=[VehicleMaintenance.Status.SCHEDULED, VehicleMaintenance.Status.IN_PROGRESS],
        scheduled_date__lt=end_date,
    )
    if maintenance.exists():
        return False, "The vehicle is scheduled for maintenance on some of the selected dates."

    return True, ""


def publish_blockers(vehicle: Vehicle):
    """Reasons a vehicle cannot be approved/published right now."""
    issues = list(compliance_issues(vehicle.provider))
    if not vehicle.prices.filter(period=VehiclePrice.Period.DAILY).exists() and not vehicle.daily_price:
        issues.append("Set a daily price before publishing.")
    if not vehicle.images.exists():
        issues.append("Add at least one vehicle photograph.")
    has_valid_doc = any(not doc.is_expired for doc in vehicle.documents.all())
    if not has_valid_doc:
        issues.append("Upload at least one valid vehicle document (registration or insurance).")
    return issues


def search_vehicles(params):
    """Filter the public vehicle catalogue from request query parameters."""
    from apps.locations.models import District

    qs = (
        Vehicle.objects.listable()
        .select_related("category", "district", "place", "provider")
        .prefetch_related("images")
    )

    q = (params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(make__icontains=q)
            | Q(model__icontains=q)
            | Q(description__icontains=q)
            | Q(category__name__icontains=q)
            | Q(district__name__icontains=q)
            | Q(place__name__icontains=q)
        )
    district = params.get("district") or ""
    if str(district).isdigit():
        qs = qs.filter(district_id=int(district))
    elif district:
        # Match a district name, town or pickup place name.
        qs = qs.filter(
            Q(district__name__iexact=district) | Q(place__name__iexact=district)
        )
    category = params.get("category") or ""
    if category:
        if str(category).isdigit():
            qs = qs.filter(category_id=int(category))
        else:
            qs = qs.filter(category__slug=category)
    arrangement = params.get("arrangement") or ""
    if arrangement == "self_drive":
        qs = qs.filter(arrangement__in=[Vehicle.Arrangement.SELF_DRIVE, Vehicle.Arrangement.BOTH])
    elif arrangement == "chauffeur":
        qs = qs.filter(arrangement__in=[Vehicle.Arrangement.CHAUFFEUR, Vehicle.Arrangement.BOTH])

    min_price = params.get("min_price") or ""
    max_price = params.get("max_price") or ""
    try:
        if min_price != "":
            qs = qs.filter(daily_price__gte=Decimal(str(min_price)))
    except Exception:
        pass
    try:
        if max_price != "":
            qs = qs.filter(daily_price__lte=Decimal(str(max_price)))
    except Exception:
        pass

    min_seats = params.get("seats") or ""
    if str(min_seats).isdigit():
        qs = qs.filter(seats__gte=int(min_seats))

    sort = params.get("sort") or "recommended"
    ordering = {
        "price_asc": "daily_price",
        "price_desc": "-daily_price",
        "newest": "-created_at",
        "rating": "-rating_average",
        "seats": "-seats",
    }.get(sort, "-is_featured")
    if sort in ordering and ordering == "-is_featured":
        qs = qs.order_by("-is_featured", "-rating_average", "-created_at")
    else:
        qs = qs.order_by(ordering, "-created_at")

    # Date-range availability filter (exclude vehicles with overlapping bookings/blocks).
    start = params.get("start_date") or ""
    end = params.get("end_date") or ""
    date_error = ""
    start_date = end_date = None
    try:
        if start and end:
            from datetime import date as date_cls

            start_date = date_cls.fromisoformat(start)
            end_date = date_cls.fromisoformat(end)
            if end_date <= start_date:
                date_error = "The return date must be after the pickup date."
            else:
                from apps.rentals.models import RentalBooking

                busy_booking = RentalBooking.objects.filter(
                    vehicle__in=qs.values("pk"),
                    status__in=BLOCKING_RENTAL_STATUSES,
                    start_date__lt=end_date,
                    end_date__gt=start_date,
                ).values("vehicle_id")
                busy_blocks = VehicleAvailability.objects.filter(
                    vehicle__in=qs.values("pk"), start_date__lt=end_date, end_date__gte=start_date
                ).values("vehicle_id")
                qs = qs.exclude(pk__in=busy_booking).exclude(pk__in=busy_blocks)
    except ValueError:
        date_error = "Enter valid dates."

    return qs, {"start_date": start_date, "end_date": end_date, "date_error": date_error}
