import re
import csv
import unicodedata
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuelroute.models import FuelStation


def normalize_place(value):
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_value.casefold()).strip()


class Command(BaseCommand):
    help = "Attach approximate city-centroid coordinates from a GeoNames US dump."

    def add_arguments(self, parser):
        parser.add_argument("geonames_path", type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        path = options["geonames_path"]
        if not path.is_file():
            raise CommandError(f"GeoNames file not found: {path}")

        # GeoNames country dump: 19 tab-separated columns, no header.
        # Keep populated-place records and choose the highest-population
        # record for each normalized city/state pair.
        city_index = {}
        with path.open("r", encoding="utf-8", newline="") as source:
            reader = csv.reader(source, delimiter="\t")
            for row_number, row in enumerate(reader, start=1):
                if len(row) < 19:
                    continue
                if row[6] != "P" or not row[7].startswith("PPL") or row[8] != "US":
                    continue
                city_key = (normalize_place(row[2] or row[1]), row[10].upper())
                if not city_key[0] or not city_key[1]:
                    continue
                try:
                    latitude = float(row[4])
                    longitude = float(row[5])
                    population = int(row[14] or 0)
                except (TypeError, ValueError):
                    continue
                if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                    continue
                current = city_index.get(city_key)
                if current is None or population > current[2]:
                    city_index[city_key] = (latitude, longitude, population)

        stations = list(FuelStation.objects.filter(
            latitude__isnull=True, longitude__isnull=True
        ))
        updates = []
        matched_city_keys = set()
        for station in stations:
            key = (normalize_place(station.city), station.state.upper())
            place = city_index.get(key)
            if place is None:
                continue
            station.latitude, station.longitude = place[0], place[1]
            station.coordinate_source = "GeoNames city centroid"
            station.coordinate_precision = FuelStation.CoordinatePrecision.APPROXIMATE
            updates.append(station)
            matched_city_keys.add(key)

        FuelStation.objects.bulk_update(
            updates,
            ["latitude", "longitude", "coordinate_source", "coordinate_precision"],
            batch_size=500,
        )
        self.stdout.write(self.style.SUCCESS(
            f"Added approximate city-centroid coordinates to {len(updates):,} stations "
            f"across {len(matched_city_keys):,} matched city/state pairs."
        ))
        self.stdout.write(
            "These are city centroids, not exact truck-stop positions. "
            "Import verified station coordinates later to improve detour accuracy."
        )
