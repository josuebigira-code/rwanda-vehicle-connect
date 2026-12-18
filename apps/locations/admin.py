from django.contrib import admin

from .models import Cell, District, Place, Sector, Village


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ("name", "province", "slug", "is_active")
    list_filter = ("province", "is_active")
    search_fields = ("name",)
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Sector)
class SectorAdmin(admin.ModelAdmin):
    list_display = ("name", "district")
    list_filter = ("district",)
    search_fields = ("name",)
    autocomplete_fields = ("district",)


@admin.register(Cell)
class CellAdmin(admin.ModelAdmin):
    list_display = ("name", "sector")
    search_fields = ("name",)
    autocomplete_fields = ("sector",)


@admin.register(Village)
class VillageAdmin(admin.ModelAdmin):
    list_display = ("name", "cell", "code")
    search_fields = ("name", "code")
    autocomplete_fields = ("cell",)


@admin.register(Place)
class PlaceAdmin(admin.ModelAdmin):
    list_display = ("name", "district", "place_type", "is_featured", "is_active")
    list_filter = ("place_type", "district", "is_featured", "is_active")
    search_fields = ("name", "district__name")
    autocomplete_fields = ("district", "sector")
