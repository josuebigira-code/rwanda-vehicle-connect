"""Import verified Rwanda administrative locations (NISR dataset) and places.

Usage:
    python manage.py seed_locations              # import everything (idempotent)
    python manage.py seed_locations --places-only
    python manage.py seed_locations --reset      # wipe and re-import hierarchy
"""
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from apps.locations.models import Cell, District, Place, Sector, Village

DATA_FILE = Path(__file__).resolve().parents[2] / "data" / "rwanda_locations.json"

PROVINCE_MAP = {
    "Umujyi wa Kigali": District.Province.KIGALI,
    "Amajyefeso": District.Province.SOUTHERN,
    "Amajyepfo": District.Province.SOUTHERN,
    "Iburengerazuba": District.Province.WESTERN,
    "Amajyaruguru": District.Province.NORTHERN,
    "Iburasirazuba": District.Province.EASTERN,
}

# Curated places: (name, district, type, description, featured)
PLACES = [
    ("Nyabugogo Bus Park", "Nyarugenge", "terminal", "Main intercity bus terminal in Kigali.", True),
    ("Remera Bus Park", "Gasabo", "terminal", "Bus and taxi park in Remera, Kigali.", True),
    ("Kigali City Centre", "Nyarugenge", "town", "Central business district of Kigali.", True),
    ("Nyamata", "Bugesera", "town", "Town of Bugesera District.", True),
    ("Rwamagana", "Rwamagana", "town", "Town of Rwamagana District.", True),
    ("Kayonza", "Kayonza", "town", "Town of Kayonza District.", False),
    ("Kibungo", "Ngoma", "town", "Town of Ngoma District.", False),
    ("Kirehe", "Kirehe", "town", "Town of Kirehe District.", False),
    ("Nyagatare", "Nyagatare", "town", "Town of Nyagatare District.", True),
    ("Kabarore", "Gatsibo", "town", "Town of Gatsibo District.", False),
    ("Musanze", "Musanze", "town", "Town of Musanze District.", True),
    ("Byumba", "Gicumbi", "town", "Town of Gicumbi District.", False),
    ("Gakenke", "Gakenke", "town", "Town of Gakenke District.", False),
    ("Tare", "Rulindo", "town", "Town of Rulindo District.", False),
    ("Butaro", "Burera", "town", "Town of Burera District.", False),
    ("Rubavu (Gisenyi)", "Rubavu", "town", "Lake Kivu town of Rubavu District.", True),
    ("Rusizi (Cyangugu)", "Rusizi", "town", "Town of Rusizi District.", True),
    ("Karongi (Kibuye)", "Karongi", "town", "Lake Kivu town of Karongi District.", False),
    ("Gihango", "Rutsiro", "town", "Town of Rutsiro District.", False),
    ("Ngororero", "Ngororero", "town", "Town of Ngororero District.", False),
    ("Mukamira", "Nyabihu", "town", "Town of Nyabihu District.", False),
    ("Nyamasheke", "Nyamasheke", "town", "Town of Nyamasheke District.", False),
    ("Huye", "Huye", "town", "Town of Huye District.", True),
    ("Nyanza", "Nyanza", "town", "Town of Nyanza District.", False),
    ("Muhanga", "Muhanga", "town", "Town of Muhanga District.", True),
    ("Ruhango", "Ruhango", "town", "Town of Ruhango District.", False),
    ("Ndora", "Gisagara", "town", "Town of Gisagara District.", False),
    ("Gasaka", "Nyamagabe", "town", "Town of Nyamagabe District.", False),
    ("Kibeho", "Nyaruguru", "town", "Town of Nyaruguru District.", False),
    ("Rukoma", "Kamonyi", "town", "Town of Kamonyi District.", False),
]


class Command(BaseCommand):
    help = "Import verified Rwanda districts, sectors, cells, villages and places."

    def add_arguments(self, parser):
        parser.add_argument("--places-only", action="store_true", help="Only seed named places.")
        parser.add_argument("--reset", action="store_true", help="Delete existing hierarchy before import.")

    def handle(self, *args, **options):
        if options["places_only"]:
            self._seed_places()
            return
        if District.objects.exists() and not options["reset"]:
            self.stdout.write(self.style.WARNING("Districts already exist. Skipping hierarchy import (use --reset to re-import)."))
            self._seed_places()
            return
        if options["reset"]:
            Village.objects.all().delete()
            Cell.objects.all().delete()
            Sector.objects.all().delete()
            Place.objects.all().delete()
            District.objects.all().delete()
        if not DATA_FILE.exists():
            self.stderr.write(self.style.ERROR(f"Dataset not found: {DATA_FILE}"))
            return
        import json

        payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        counts = {"districts": 0, "sectors": 0, "cells": 0, "villages": 0}
        with transaction.atomic():
            for province in payload["provinces"]:
                province_name = PROVINCE_MAP.get(province["name"], District.Province.KIGALI)
                for district_data in province["districts"]:
                    district, _ = District.objects.update_or_create(
                        name=district_data["name"],
                        defaults={"province": province_name, "slug": slugify(district_data["name"])},
                    )
                    counts["districts"] += 1
                    for sector_data in district_data["sectors"]:
                        sector = Sector.objects.create(
                            district=district, name=sector_data["name"], slug=slugify(sector_data["name"])
                        )
                        counts["sectors"] += 1
                        # Cells and villages are inserted per sector to keep memory low.
                        for cell_data in sector_data["cells"]:
                            cell = Cell.objects.create(sector=sector, name=cell_data["name"])
                            counts["cells"] += 1
                            villages = cell_data.get("villages", [])
                            if villages:
                                Village.objects.bulk_create(
                                    [
                                        Village(cell=cell, name=v["name"], code=str(v.get("id", ""))[:32])
                                        for v in villages
                                    ],
                                    batch_size=500,
                                )
                                counts["villages"] += len(villages)
        self.stdout.write(
            self.style.SUCCESS(
                "Imported {districts} districts, {sectors} sectors, {cells} cells, {villages} villages.".format(**counts)
            )
        )
        self._seed_places()

    def _seed_places(self):
        created = 0
        for name, district_name, place_type, description, featured in PLACES:
            district = District.objects.filter(name=district_name).first()
            if not district:
                self.stderr.write(f"District not found for place {name}: {district_name}")
                continue
            _, was_created = Place.objects.update_or_create(
                name=name,
                district=district,
                defaults={
                    "place_type": place_type,
                    "description": description,
                    "is_featured": featured,
                    "is_active": True,
                },
            )
            created += int(was_created)
        self.stdout.write(self.style.SUCCESS(f"Places ready ({created} new)."))
