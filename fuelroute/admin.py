from django.contrib import admin
from .models import FuelPriceObservation, FuelStation, GeocodeCache


class PriceObservationInline(admin.TabularInline):
    model = FuelPriceObservation
    extra = 0
    can_delete = False


@admin.register(FuelStation)
class FuelStationAdmin(admin.ModelAdmin):
    list_display = ("opis_id", "name", "city", "state", "reference_price", "observation_count", "coordinate_precision")
    list_filter = ("state", "coordinate_precision")
    search_fields = ("opis_id", "name", "city", "state")
    inlines = [PriceObservationInline]


@admin.register(GeocodeCache)
class GeocodeCacheAdmin(admin.ModelAdmin):
    list_display = ("normalized_query", "latitude", "longitude", "provider", "created_at")
    search_fields = ("normalized_query", "display_name")
