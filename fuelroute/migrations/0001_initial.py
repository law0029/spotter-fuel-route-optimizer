# Generated for the initial Spotter Fuel Route Optimizer schema.
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    initial = True
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="FuelStation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("opis_id", models.CharField(db_index=True, max_length=32, unique=True)),
                ("name", models.CharField(max_length=255)),
                ("address", models.CharField(blank=True, max_length=255)),
                ("city", models.CharField(max_length=120)),
                ("state", models.CharField(max_length=12)),
                ("latitude", models.FloatField(blank=True, null=True)),
                ("longitude", models.FloatField(blank=True, null=True)),
                ("coordinate_source", models.CharField(blank=True, max_length=80)),
                ("coordinate_precision", models.CharField(
                    choices=[("exact", "Exact station coordinate"), ("approximate", "Approximate city-level coordinate"), ("unknown", "Unknown")],
                    default="unknown", max_length=16,
                )),
                ("reference_price", models.DecimalField(blank=True, decimal_places=6, max_digits=10, null=True)),
                ("min_observed_price", models.DecimalField(blank=True, decimal_places=6, max_digits=10, null=True)),
                ("max_observed_price", models.DecimalField(blank=True, decimal_places=6, max_digits=10, null=True)),
                ("observation_count", models.PositiveIntegerField(default=0)),
                ("imported_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["state", "city", "name"]},
        ),
        migrations.CreateModel(
            name="GeocodeCache",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("normalized_query", models.CharField(max_length=300, unique=True)),
                ("latitude", models.FloatField()),
                ("longitude", models.FloatField()),
                ("display_name", models.CharField(blank=True, max_length=500)),
                ("provider", models.CharField(default="nominatim", max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.CreateModel(
            name="FuelPriceObservation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("rack_id", models.CharField(max_length=32)),
                ("retail_price", models.DecimalField(decimal_places=6, max_digits=10)),
                ("source_row_count", models.PositiveIntegerField(default=1)),
                ("station", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="observations", to="fuelroute.fuelstation")),
            ],
            options={"ordering": ["station_id", "rack_id", "retail_price"]},
        ),
        migrations.AddIndex(
            model_name="fuelstation",
            index=models.Index(fields=["state", "city"], name="fuelroute_f_state_3d8c5d_idx"),
        ),
        migrations.AddIndex(
            model_name="fuelstation",
            index=models.Index(fields=["latitude", "longitude"], name="fuelroute_f_latitud_8a24c1_idx"),
        ),
        migrations.AddIndex(
            model_name="fuelstation",
            index=models.Index(fields=["reference_price"], name="fuelroute_f_referen_8a2a14_idx"),
        ),
        migrations.AddConstraint(
            model_name="fuelpriceobservation",
            constraint=models.UniqueConstraint(fields=("station", "rack_id", "retail_price"), name="unique_station_rack_price_observation"),
        ),
    ]
