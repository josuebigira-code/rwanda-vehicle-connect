"""Shared helpers for the provider dashboard views."""
import os
from datetime import date

from django.http import FileResponse, Http404
from django.utils import timezone


def _month_starts(count=6):
    today = timezone.localdate()
    months = []
    year, month = today.year, today.month
    for _ in range(count):
        months.append(date(year, month, 1))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(months))


def _file_response(field_file, filename):
    if not field_file:
        raise Http404("File not found.")
    try:
        return FileResponse(
            field_file.open("rb"),
            as_attachment=True,
            filename=os.path.basename(filename or field_file.name),
        )
    except FileNotFoundError:
        raise Http404("File not found.")
