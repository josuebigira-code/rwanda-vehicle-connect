import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django import template
from django.conf import settings
from django.template.defaultfilters import stringfilter

register = template.Library()


@register.filter
def rwf(value):
    """Format a number as Rwandan francs: 100000 -> 'RWF 100,000'."""
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return ""
    negative = amount < 0
    amount = abs(amount)
    whole = int(amount)
    formatted = f"{whole:,}"
    if amount != whole:
        formatted += f".{str(amount).split('.')[1][:2]}"
    return f"{'-' if negative else ''}RWF {formatted}"


@register.filter
def rwf_plain(value):
    """Format without currency prefix: 100000 -> '100,000'."""
    try:
        return f"{int(Decimal(str(value))):,}"
    except (InvalidOperation, TypeError, ValueError):
        return ""


@register.filter
@stringfilter
def initials(value):
    parts = [p for p in value.replace("-", " ").split() if p]
    return "".join(p[0].upper() for p in parts[:2]) or "?"


@register.simple_tag(takes_context=True)
def query_transform(context, **kwargs):
    """Rebuild the current query string with some parameters replaced.

    Used for pagination and filter links so users never lose active filters.
    """
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value is None or value == "":
            query.pop(key, None)
        else:
            query[key] = str(value)
    return query.urlencode()


@register.filter
def split_ints(value):
    """'4,7,10' -> [4, 7, 10] for simple select options."""
    result = []
    for part in str(value).split(","):
        part = part.strip()
        if part.isdigit():
            result.append(int(part))
    return result


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def status_tone(status):
    """Map a domain status to a Bootstrap-style tone used by badges."""
    tones = {
        # booking / trip / provider / payment statuses
        "confirmed": "success",
        "completed": "success",
        "verified": "success",
        "active": "success",
        "successful": "success",
        "settled": "success",
        "paid": "success",
        "arrived": "success",
        "available": "success",
        "in_progress": "info",
        "under_review": "info",
        "boarding": "info",
        "departed": "info",
        "scheduled": "primary",
        "pending_approval": "warning",
        "pending": "warning",
        "pending_payment": "warning",
        "awaiting_payment": "warning",
        "delayed": "warning",
        "processing": "warning",
        "held": "warning",
        "accrued": "warning",
        "open": "warning",
        "draft": "secondary",
        "closed": "secondary",
        "archived": "secondary",
        "cancelled": "danger",
        "rejected": "danger",
        "failed": "danger",
        "suspended": "danger",
        "expired": "danger",
        "released": "secondary",
        "booked": "success",
        "blocked": "secondary",
    }
    return tones.get(str(status).lower(), "secondary")


_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


@register.simple_tag
def background_images():
    """List image filenames in static/img/backgrounds so new ones shuffle too."""
    base = Path(settings.BASE_DIR) / "static" / "img" / "backgrounds"
    if not base.exists():
        return []
    files = [p.name for p in base.iterdir() if p.is_file() and p.suffix.lower() in _IMAGE_EXTS]
    files.sort()
    return files
