"""Shared helpers for the admin dashboard views."""
from django.core.paginator import Paginator


def _paginate(request, queryset, per_page=25):
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    return page, page.object_list


def _parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
