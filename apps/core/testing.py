"""Shared test factories. Used only by the test suite.

No module in this file is imported by application code.
"""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.accounts.models import Role, User

PASSWORD = "TestPass!2345"


def make_user(email, full_name="Test User", role=Role.CUSTOMER, *, phone=None, password=PASSWORD, **extra):
    user = User.objects.create_user(email=email, password=password, full_name=full_name, role=role, **extra)
    if phone:
        user.phone = phone
        user.save(update_fields=["phone"])
    return user


def make_admin(email="admin@example.com", full_name="Admin User"):
    return make_user(email, full_name, Role.ADMIN, is_staff=True, is_superuser=True)


def make_customer(email="customer@example.com", full_name="Test Customer", phone="0788000001"):
    return make_user(email, full_name, Role.CUSTOMER, phone=phone)


def make_provider(
    *,
    email="provider@example.com",
    full_name="Test Provider",
    business_name="Kigali Wheels Ltd",
    district=None,
    phone="0788000002",
    category="rental_business",
    verified=True,
    status=None,
):
    from apps.locations.models import District
    from apps.providers.models import ProviderProfile

    district = district or District.objects.first() or make_district()
    user = make_user(email, full_name, Role.PROVIDER, phone=phone)
    profile = ProviderProfile.objects.create(
        user=user,
        category=category,
        business_name=business_name,
        phone=phone,
        email=email,
        district=district,
        address="KG 11 Ave, Kigali",
        status=status or (ProviderProfile.Status.VERIFIED if verified else ProviderProfile.Status.PENDING),
        verified_at=timezone.now() if verified else None,
    )
    return profile


def make_district(name="Gasabo", province="Kigali City", slug=None):
    from apps.locations.models import District

    slug = slug or name.lower().replace(" ", "-")
    district, _ = District.objects.get_or_create(name=name, defaults={"province": province, "slug": slug})
    return district


def make_place(name, district=None, *, is_featured=True):
    from apps.locations.models import Place

    district = district or make_district()
    place, _ = Place.objects.get_or_create(name=name, district=district, defaults={"is_featured": is_featured})
    return place


def make_category(name="Cars", slug="cars", icon="bi-car-front", sort_order=1):
    from apps.vehicles.models import VehicleCategory

    category, _ = VehicleCategory.objects.get_or_create(
        slug=slug, defaults={"name": name, "icon": icon, "sort_order": sort_order}
    )
    return category


def make_vehicle(
    provider,
    *,
    category=None,
    district=None,
    place=None,
    title_make="Toyota",
    model="RAV4",
    daily_price=Decimal("50000"),
    weekly_price=Decimal("300000"),
    monthly_price=Decimal("1000000"),
    chauffeur_daily_fee=Decimal("20000"),
    arrangement="both",
    instant_booking=True,
    status="active",
    registration_number=None,
    seats=5,
    **extra,
):
    from apps.vehicles.models import Vehicle

    category = category or make_category()
    district = district or provider.district
    place = place or make_place("Remera", district)
    registration_number = registration_number or f"RAC {Vehicle.objects.count() + 100}A"
    defaults = dict(
        provider=provider,
        category=category,
        make=title_make,
        model=model,
        year=2022,
        registration_number=registration_number,
        color="White",
        seats=seats,
        doors=4,
        transmission="automatic",
        fuel_type="petrol",
        arrangement=arrangement,
        daily_price=daily_price,
        weekly_price=weekly_price,
        monthly_price=monthly_price,
        chauffeur_daily_fee=chauffeur_daily_fee,
        district=district,
        place=place,
        pickup_address="KG 11 Ave, Remera",
        description="A clean, reliable vehicle.",
        features="Air conditioning, GPS",
        status=status,
        is_verified=(status == "active"),
        instant_booking=instant_booking,
        approved_at=timezone.now() if status == "active" else None,
    )
    defaults.update(extra)
    return Vehicle.objects.create(**defaults)


def make_route(origin=None, destination=None):
    from apps.shared_transport.services import create_route

    origin = origin or make_place("Nyabugogo Terminal")
    district = make_district("Musanze", "Northern Province", "musanze")
    destination = destination or make_place("Musanze Town", district)
    if origin.pk == destination.pk:
        destination = make_place("Huye Town", make_district("Huye", "Southern Province", "huye"))
    try:
        return create_route(origin=origin, destination=destination, distance_km=Decimal("95"), estimated_minutes=120)
    except Exception:
        from apps.shared_transport.models import TransportRoute

        return TransportRoute.objects.get(origin=origin, destination=destination)


def make_trip(
    provider,
    *,
    route=None,
    departure_time=None,
    total_seats=14,
    fare=Decimal("5000"),
    vehicle=None,
    **extra,
):
    from apps.shared_transport.services import create_trip

    route = route or make_route()
    departure_time = departure_time or (timezone.now() + timedelta(days=2)).replace(microsecond=0)
    return create_trip(
        provider=provider,
        route=route,
        departure_time=departure_time,
        total_seats=total_seats,
        fare=fare,
        vehicle=vehicle,
        **extra,
    )


def sandbox_callback(client, reference, *, status="successful", amount=None, event_id=None, gateway_reference=""):
    """Send a correctly signed sandbox gateway callback through the real callback URL."""
    import json

    from django.urls import reverse

    from apps.payments.gateways.sandbox import SandboxGateway

    gateway = SandboxGateway()
    payload = {
        "reference": reference,
        "event_id": event_id or f"{reference}-{status}-1",
        "status": status,
        "gateway_reference": gateway_reference or f"SBX-{reference}",
    }
    if amount is not None:
        payload["amount"] = str(amount)
    body = json.dumps(payload).encode("utf-8")
    return client.post(
        reverse("payments:callback", args=["sandbox"]),
        data=body,
        content_type="application/json",
        HTTP_X_SANDBOX_SIGNATURE=gateway.sign(body),
    )
