"""Account services: login throttling and account helpers."""
from django.core.cache import cache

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
