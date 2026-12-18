"""Rwanda administrative hierarchy and named places.

Hierarchy: District -> Sector -> Cell -> Village. Seeded from the NISR
"List of Villages" dataset (see `seed_locations` management command).
`Place` is a named pickup point, terminal, town or landmark.
"""
from django.core.exceptions import ValidationError
from django.db import models


class District(models.Model):
    class Province(models.TextChoices):
        KIGALI = "Kigali City", "Kigali City"
        NORTHERN = "Northern Province", "Northern Province"
        SOUTHERN = "Southern Province", "Southern Province"
        EASTERN = "Eastern Province", "Eastern Province"
        WESTERN = "Western Province", "Western Province"

    name = models.CharField(max_length=80, unique=True)
    province = models.CharField(max_length=40, choices=Province.choices, db_index=True)
    slug = models.SlugField(max_length=100, unique=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def province_short(self):
        return self.province.replace(" Province", "").replace(" City", "")


class Sector(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="sectors")
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=120, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["district", "name"], name="uniq_sector_per_district")]

    def __str__(self):
        return f"{self.name} ({self.district.name})"


class Cell(models.Model):
    sector = models.ForeignKey(Sector, on_delete=models.CASCADE, related_name="cells")
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["sector", "name"], name="uniq_cell_per_sector")]

    def __str__(self):
        return f"{self.name} ({self.sector.name})"


class Village(models.Model):
    cell = models.ForeignKey(Cell, on_delete=models.CASCADE, related_name="villages")
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=32, blank=True, db_index=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["cell", "name"])]

    def __str__(self):
        return self.name


class Place(models.Model):
    class PlaceType(models.TextChoices):
        TOWN = "town", "Town"
        TERMINAL = "terminal", "Bus / taxi terminal"
        PICKUP_POINT = "pickup_point", "Pickup point"
        LANDMARK = "landmark", "Landmark"

    name = models.CharField(max_length=120)
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="places")
    sector = models.ForeignKey(Sector, null=True, blank=True, on_delete=models.SET_NULL, related_name="places")
    place_type = models.CharField(max_length=20, choices=PlaceType.choices, default=PlaceType.TOWN)
    description = models.TextField(blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    is_featured = models.BooleanField(default=False, help_text="Show in origin/destination quick lists.")

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["name", "district"], name="uniq_place_per_district")]

    def __str__(self):
        return f"{self.name}, {self.district.name}"

    def clean(self):
        if self.sector_id and self.district_id and self.sector.district_id != self.district_id:
            raise ValidationError({"sector": "The sector must belong to the chosen district."})

    @property
    def full_name(self):
        return f"{self.name}, {self.district.name}"
