from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import District, Sector


@require_GET
def sectors_by_district(request, district_id):
    """JSON list of sectors for cascading district -> sector selects."""
    sectors = Sector.objects.filter(district_id=district_id, district__is_active=True).order_by("name")
    return JsonResponse({"results": [{"id": s.pk, "name": s.name} for s in sectors]})
