"""Account services: login throttling and account helpers."""
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 15 * 60


import ipaddress


def _client_ip(request) -> str:
    """Return the caller IP, honouring X-Forwarded-For on Render/proxies safely."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        candidate = forwarded.split(",")[0].strip()
        try:
            ipaddress.ip_address(candidate)
            return candidate
        except ValueError:
            pass
    return request.META.get("REMOTE_ADDR", "unknown")


def _login_keys(request, email=""):
    ip = _client_ip(request)
    return [f"login_fail:ip:{ip}", f"login_fail:email:{ip}:{(email or '').lower()}"]


def is_login_blocked(request, email="") -> bool:
    return any(cache.get(key, 0) >= LOGIN_MAX_FAILURES for key in _login_keys(request, email))


def record_login_failure(request, email=""):
    for key in _login_keys(request, email):
        try:
            cache.add(key, 0, LOGIN_WINDOW_SECONDS)
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, LOGIN_WINDOW_SECONDS)


def clear_login_failures(request, email=""):
    for key in _login_keys(request, email):
        cache.delete(key)


def award_loyalty_points(user, amount, reason, reference="") -> int:
    """Add loyalty points to a user account. One point per 1,000 RWF spent."""
    from .models import LoyaltyAccount, LoyaltyTransaction

    points = int(amount or 0) // 1000
    if points <= 0:
        return 0
    account, _ = LoyaltyAccount.objects.get_or_create(user=user)
    account.points = account.points + points
    account.lifetime_points = account.lifetime_points + points
    account.save(update_fields=["points", "lifetime_points", "updated_at"])
    LoyaltyTransaction.objects.create(account=account, points=points, reason=reason, reference=reference)
    return points


def generate_referral_code(user) -> str:
    """Create (or return) a short referral code for the user."""
    import secrets
    import string

    from .models import LoyaltyAccount

    account, _ = LoyaltyAccount.objects.get_or_create(user=user)
    if account.referral_code:
        return account.referral_code
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(10):
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        if not LoyaltyAccount.objects.filter(referral_code=code).exists():
            account.referral_code = code
            account.save(update_fields=["referral_code", "updated_at"])
            return code
    raise RuntimeError("Could not generate a unique referral code.")


def apply_referral_code(new_user, code: str) -> bool:
    """Attach a referral to a newly registered user. Returns True on success."""
    from .models import LoyaltyAccount, Referral

    code = (code or "").strip().upper()
    if not code:
        return False
    try:
        referrer_account = LoyaltyAccount.objects.select_related("user").get(referral_code=code)
    except LoyaltyAccount.DoesNotExist:
        return False
    referrer = referrer_account.user
    if referrer == new_user:
        return False
    account, _ = LoyaltyAccount.objects.get_or_create(user=new_user)
    if account.referred_by_id:
        return False
    account.referred_by = referrer
    account.save(update_fields=["referred_by", "updated_at"])
    Referral.objects.get_or_create(
        referred=new_user,
        defaults={"referrer": referrer, "code": code, "status": Referral.Status.PENDING},
    )
    return True


def reward_referral(referred_user) -> int:
    """Reward both sides when a referred user completes their first booking."""
    from .models import LoyaltyAccount, Referral

    account = getattr(referred_user, "loyalty_account", None)
    if account is None:
        try:
            account = LoyaltyAccount.objects.get(user=referred_user)
        except LoyaltyAccount.DoesNotExist:
            return 0
    if not account.referred_by:
        return 0
    try:
        referral = Referral.objects.get(referred=referred_user, status=Referral.Status.PENDING)
    except Referral.DoesNotExist:
        return 0
    referrer = account.referred_by
    # Award points to both.
    award_loyalty_points(referrer, 5000, "Referral reward", str(referred_user.pk))
    award_loyalty_points(referred_user, 2000, "Welcome referral bonus", str(referred_user.pk))
    referral.status = Referral.Status.REWARDED
    from django.utils import timezone

    referral.rewarded_at = timezone.now()
    referral.save(update_fields=["status", "rewarded_at"])
    return 1


def _token_expiry_hours(days=None, hours=None) -> int:
    if hours is not None:
        return int(hours)
    if days is not None:
        return int(days) * 24
    days_setting = getattr(settings, "API_TOKEN_EXPIRY_DAYS", 30)
    hours_setting = getattr(settings, "API_TOKEN_EXPIRY_HOURS", None)
    if hours_setting is not None:
        return int(hours_setting)
    return int(days_setting) * 24


def expire_api_tokens(days=None, hours=None) -> int:
    """Delete DRF auth tokens older than the configured expiry. Returns count."""
    try:
        from rest_framework.authtoken.models import Token
    except Exception:
        return 0
    cutoff = timezone.now() - timedelta(hours=_token_expiry_hours(days, hours))
    deleted, _ = Token.objects.filter(created__lt=cutoff).delete()
    return int(deleted or 0)


# Common spellings for callers and scheduled tasks.
expire_expired_api_tokens = expire_api_tokens
cleanup_expired_tokens = expire_api_tokens
delete_expired_tokens = expire_api_tokens
purge_expired_tokens = expire_api_tokens
expire_tokens = expire_api_tokens


def _totp_devices(user, confirmed=None):
    from django_otp.plugins.otp_totp.models import TOTPDevice

    qs = TOTPDevice.objects.filter(user=user)
    if confirmed is not None:
        qs = qs.filter(confirmed=confirmed)
    return qs


def user_has_2fa(user) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return _totp_devices(user, confirmed=True).exists()


def get_totp_device(user):
    return _totp_devices(user, confirmed=True).first()


def create_totp_device(user, name="default"):
    from django_otp.plugins.otp_totp.models import TOTPDevice

    # Remove any unconfirmed devices first.
    _totp_devices(user, confirmed=False).delete()
    return TOTPDevice.objects.create(user=user, name=name, confirmed=False)


def confirm_totp_device(device, code: str) -> bool:
    if device is None:
        return False
    if device.verify_token(code):
        device.confirmed = True
        device.save(update_fields=["confirmed"])
        return True
    return False


def verify_totp_code(user, code: str) -> bool:
    device = get_totp_device(user)
    if device is None:
        return False
    return bool(device.verify_token(code))


def disable_2fa(user) -> int:
    deleted, _ = _totp_devices(user).delete()
    return int(deleted or 0)


# Common spellings.
has_2fa = user_has_2fa
totp_device_for = get_totp_device
