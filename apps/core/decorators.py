"""Reusable view decorators for abuse protection and monitoring.

These decorators wrap ordinary Django views. They are deliberately small and
cache-backed so they work identically in development (LocMemCache) and in
production (Redis).
"""
from functools import wraps

from django.http import HttpResponse

from .services import check_rate_limit

_DEFAULT_LIMIT = 60
_DEFAULT_WINDOW = 60


def _resolve_window(window_seconds=None, window=None, window_minutes=None):
    if window_seconds is not None:
        return int(window_seconds)
    if window is not None:
        return int(window)
    if window_minutes is not None:
        return int(window_minutes) * 60
    return _DEFAULT_WINDOW


def rate_limit(
    scope="default",
    limit=None,
    window_seconds=None,
    window=None,
    window_minutes=None,
    status_code=429,
    message="Too many requests. Please try again later.",
):
    """Limit how often a client IP may call a view.

    Usage::

        @rate_limit("login", limit=20, window_seconds=60)
        def login_view(request): ...

    The first positional argument may also be the view itself, which lets the
    decorator be used without configuration: ``@rate_limit``.
    """
    # Support ``@rate_limit`` without a call.
    if callable(scope) and limit is None and window_seconds is None and window is None:
        view = scope
        scope = "default"
        limit = _DEFAULT_LIMIT
        window_seconds = _DEFAULT_WINDOW
        return _wrap(view, scope, limit, window_seconds, status_code, message)

    if limit is None:
        limit = _DEFAULT_LIMIT
    limit = int(limit)
    window_seconds = _resolve_window(window_seconds, window, window_minutes)

    def decorator(view):
        return _wrap(view, scope, limit, window_seconds, status_code, message)

    return decorator


def _wrap(view, scope, limit, window_seconds, status_code, message):
    @wraps(view)
    def _wrapped(*args, **kwargs):
        request = None
        if args and hasattr(args[0], "META"):
            request = args[0]
        elif len(args) >= 2 and hasattr(args[1], "META"):
            request = args[1]
        else:
            request = kwargs.get("request")
        if request is not None and not check_rate_limit(request, str(scope), limit, window_seconds):
            response = HttpResponse(message, status=status_code, content_type="text/plain; charset=utf-8")
            response["Retry-After"] = str(window_seconds)
            return response
        return view(*args, **kwargs)

    _wrapped.rate_limit_scope = str(scope)
    _wrapped.rate_limit_limit = limit
    _wrapped.rate_limit_window = window_seconds
    return _wrapped


# Aliases for callers that use a different spelling.
ratelimit = rate_limit
rate_limited = rate_limit
throttle = rate_limit
rate_limit_view = rate_limit
ratelimit_view = rate_limit
rate_limiter = rate_limit