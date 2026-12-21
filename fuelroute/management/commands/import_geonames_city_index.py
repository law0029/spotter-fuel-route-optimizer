import csv
import re
import unicodedata
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuelroute.models import GeocodeCache


def normalize_place(value):
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_value.casefold()).strip()


class Command(BaseCommand):
    help = "Import the compact GeoNames US populated-place index for local city lookup."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        path = options["csv_path"]
        if not path.is_file():
            raise CommandError(f"GeoNames city index not found: {path}")

        entries = {}
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            required = {"city", "state", "latitude", "longitude"}
            if not required.issubset(reader.fieldnames or []):
                raise CommandError("City index must contain city, state, latitude and longitude columns.")
            for row in reader:
                city = (row.get("city") or "").strip()
                state = (row.get("state") or "").strip().upper()
                key = f"{normalize_place(city)}, {state.lower()}"
                if not city or len(state) != 2 or key.startswith(","):
                    continue
                try:
                    latitude = float(row["latitude"])
                    longitude = float(row["longitude"])
                except (TypeError, ValueError):
                    continue
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    continue
                entries[key] = GeocodeCache(
                    normalized_query=key,
                    latitude=latitude,
                    longitude=longitude,
                    display_name=f"{city}, {state}, USA",
                    provider="GeoNames US populated-place index",
                )

        objects = list(entries.values())
        for offset in range(0, len(objects), 2000):
            GeocodeCache.objects.bulk_create(
                objects[offset:offset + 2000],
                update_conflicts=True,
                update_fields=["latitude", "longitude", "display_name", "provider"],
                unique_fields=["normalized_query"],
            )

        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(objects):,} unique US city/state lookup entries from {path.name}."
        ))
