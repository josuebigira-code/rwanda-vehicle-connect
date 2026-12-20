"""Small helpers shared by all apps.

Complex business rules live in each app's `services.py`; this module only
provides platform-setting access, reference generation and audit logging.
"""
from decimal import Decimal, InvalidOperation
import secrets

from django.core.cache import cache

from .models import AuditLog, PlatformSetting


def get_setting(key, default=None):
    return PlatformSetting.get_value(key, default)


def get_str_setting(key, default=""):
    value = PlatformSetting.get_value(key, None)
    return default if value is None else str(value)


def get_int_setting(key, default: int) -> int:
    try:
        return int(PlatformSetting.get_value(key, default))
    except (TypeError, ValueError):
        return default


def get_decimal_setting(key, default) -> Decimal:
    try:
        value = PlatformSetting.get_value(key, default)
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(str(default))


def get_bool_setting(key, default: bool = False) -> bool:
    value = PlatformSetting.get_value(key, default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def get_commission_rate() -> Decimal:
    """Current platform commission percentage (e.g. Decimal('5.00'))."""
    rate = get_decimal_setting("commission.rate_percent", "5.00")
    if rate < 0:
        return Decimal("0.00")
    return rate


def get_rental_payment_policy() -> str:
    policy = get_str_setting("rental.payment_policy", "record_only")
    if policy not in ("record_only", "deposit", "full_online"):
        return "record_only"
    return policy


REFERENCE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def create_reference(prefix: str, length: int = 6) -> str:
    """Human-friendly, hard-to-guess reference such as RVC-7KQ2M9."""
    token = "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(length))
    return f"{prefix}-{token}"


import ipaddress


def check_rate_limit(request, scope: str, limit: int, window_seconds: int) -> bool:
    """Return True when the request is allowed, False when it is over the limit."""
    ip = client_ip(request) or "unknown"
    key = f"rate_limit:{scope}:{ip}"
    count = cache.get(key, 0)
    if count >= limit:
        return False
    try:
        cache.add(key, 0, window_seconds)
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, window_seconds)
    return True


def client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        candidate = forwarded.split(",")[0].strip()
        try:
            ipaddress.ip_address(candidate)
            return candidate
        except ValueError:
            pass
    return request.META.get("REMOTE_ADDR")


def log_audit(actor, action: str, target=None, description: str = "", request=None) -> AuditLog:
    """Record an audit entry. Never raises on bad input."""
    target_type = ""
    target_id = ""
    if target is not None:
        target_type = target._meta.model_name if hasattr(target, "_meta") else ""
        target_id = str(getattr(target, "pk", target))
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        target_type=target_type,
        target_id=target_id,
        description=description,
        ip_address=client_ip(request),
    )


# Average passenger car/bus CO2 per passenger-km (kg). Conservative estimate.
CO2_KG_PER_PASSENGER_KM = 0.12


def estimate_carbon_kg(distance_km, passengers: int = 1) -> float:
    """Rough CO2 estimate in kg for a trip of given distance and passenger count."""
    try:
        km = float(distance_km or 0)
    except (TypeError, ValueError):
        km = 0.0
    passengers = max(int(passengers or 1), 1)
    return round(km * CO2_KG_PER_PASSENGER_KM * passengers, 2)


def record_carbon_offset(user, target_type: str, target_id, estimated_kg, offset_amount_rwf=0):
    from .models import CarbonOffset

    return CarbonOffset.objects.create(
        user=user,
        target_type=target_type,
        target_id=str(target_id),
        estimated_kg=estimated_kg,
        offset_amount_rwf=offset_amount_rwf,
    )
