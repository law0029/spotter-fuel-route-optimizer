from django.db import models


class FuelStation(models.Model):
    """A physical truck stop, keyed by the source OPIS identifier."""

    class CoordinatePrecision(models.TextChoices):
        EXACT = "exact", "Exact station coordinate"
        APPROXIMATE = "approximate", "Approximate city-level coordinate"
        UNKNOWN = "unknown", "Unknown"

    opis_id = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=12)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    coordinate_source = models.CharField(max_length=80, blank=True)
    coordinate_precision = models.CharField(
        max_length=16, choices=CoordinatePrecision.choices,
        default=CoordinatePrecision.UNKNOWN,
    )
    reference_price = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    min_observed_price = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    max_observed_price = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    observation_count = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["state", "city", "name"]
        indexes = [
            models.Index(fields=["state", "city"], name="fuelroute_f_state_3d8c5d_idx"),
            models.Index(fields=["latitude", "longitude"], name="fuelroute_f_latitud_8a24c1_idx"),
            models.Index(fields=["reference_price"], name="fuelroute_f_referen_8a2a14_idx"),
        ]

    def __str__(self):
        return f"{self.name} ({self.city}, {self.state})"


class FuelPriceObservation(models.Model):
    """A distinct price/rack observation; the source contains no observation timestamp."""

    station = models.ForeignKey(FuelStation, on_delete=models.CASCADE, related_name="observations")
    rack_id = models.CharField(max_length=32)
    retail_price = models.DecimalField(max_digits=10, decimal_places=6)
    source_row_count = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["station", "rack_id", "retail_price"],
                name="unique_station_rack_price_observation",
            )
        ]
        ordering = ["station_id", "rack_id", "retail_price"]


class GeocodeCache(models.Model):
    """Persistent cache for user-entered origin and destination geocoding."""

    normalized_query = models.CharField(max_length=300, unique=True)
    latitude = models.FloatField()
    longitude = models.FloatField()
    display_name = models.CharField(max_length=500, blank=True)
    provider = models.CharField(max_length=80, default="local-city-index")
    created_at = models.DateTimeField(auto_now_add=True)
