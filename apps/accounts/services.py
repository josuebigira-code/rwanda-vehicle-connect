"""Account services: login throttling and account helpers."""
from django.core.cache import cache

LOGIN_MAX_FAILURES = 8
LOGIN_WINDOW_SECONDS = 15 * 60


def _login_keys(request, email=""):
    ip = request.META.get("REMOTE_ADDR", "unknown")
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
