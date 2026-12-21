import csv
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from statistics import median

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuelroute.models import FuelPriceObservation, FuelStation


COLUMN_MAP = {
    "OPIS Truckstop ID": "opis_id",
    "Truckstop Name": "name",
    "Address": "address",
    "City": "city",
    "State": "state",
    "Rack ID": "rack_id",
    "Retail Price": "retail_price",
}


class Command(BaseCommand):
    help = "Import the assessment fuel-price CSV without discarding price observations."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        path = options["csv_path"]
        if not path.is_file():
            raise CommandError(f"CSV file not found: {path}")

        grouped = defaultdict(list)
        exact_rows = set()
        duplicate_rows = 0
        source_rows = 0

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as source:
                reader = csv.DictReader(source)
                missing = set(COLUMN_MAP) - set(reader.fieldnames or [])
                if missing:
                    raise CommandError(f"CSV is missing required columns: {', '.join(sorted(missing))}")

                for row_number, row in enumerate(reader, start=2):
                    source_rows += 1
                    signature = tuple((row.get(column) or "").strip() for column in COLUMN_MAP)
                    if signature in exact_rows:
                        duplicate_rows += 1
                    else:
                        exact_rows.add(signature)

                    try:
                        opis_id = str(int(row["OPIS Truckstop ID"]))
                        price = Decimal(row["Retail Price"]).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
                    except (ValueError, InvalidOperation, TypeError) as exc:
                        raise CommandError(f"Invalid station ID or retail price at CSV row {row_number}.") from exc
                    if price <= 0:
                        raise CommandError(f"Retail price must be positive at CSV row {row_number}.")

                    item = {
                        "opis_id": opis_id,
                        "name": (row["Truckstop Name"] or "").strip(),
                        "address": (row["Address"] or "").strip(),
                        "city": (row["City"] or "").strip(),
                        "state": (row["State"] or "").strip(),
                        "rack_id": str(row["Rack ID"]).strip(),
                        "retail_price": price,
                    }
                    if not item["name"] or not item["city"] or not item["state"]:
                        raise CommandError(f"Missing station identity fields at CSV row {row_number}.")
                    grouped[opis_id].append(item)
        except UnicodeDecodeError as exc:
            raise CommandError("Could not decode the CSV as UTF-8.") from exc

        station_ids = list(grouped)
        existing = {
            station.opis_id: station
            for station in FuelStation.objects.filter(opis_id__in=station_ids)
        }
        station_objects = []
        observation_objects = []

        for opis_id, records in grouped.items():
            metadata_counts = Counter(
                (row["name"], row["address"], row["city"], row["state"])
                for row in records
            )
            name, address, city, state = metadata_counts.most_common(1)[0][0]
            distinct_prices = {}
            for row in records:
                key = (row["rack_id"], row["retail_price"])
                distinct_prices[key] = distinct_prices.get(key, 0) + 1

            prices = [price for (_, price) in distinct_prices]
            reference = Decimal(str(median([float(price) for price in prices]))).quantize(
                Decimal("0.000001"), rounding=ROUND_HALF_UP
            )
            station = existing.get(opis_id) or FuelStation(opis_id=opis_id)
            station.name = name
            station.address = address
            station.city = city
            station.state = state
            station.reference_price = reference
            station.min_observed_price = min(prices)
            station.max_observed_price = max(prices)
            station.observation_count = len(prices)
            station_objects.append(station)

        FuelStation.objects.bulk_create(
            station_objects,
            update_conflicts=True,
            unique_fields=["opis_id"],
            update_fields=[
                "name", "address", "city", "state", "reference_price",
                "min_observed_price", "max_observed_price", "observation_count",
            ],
            batch_size=500,
        )

        saved_stations = {
            station.opis_id: station
            for station in FuelStation.objects.filter(opis_id__in=station_ids)
        }
        FuelPriceObservation.objects.filter(station__opis_id__in=station_ids).delete()
        for opis_id, records in grouped.items():
            distinct_prices = {}
            for row in records:
                key = (row["rack_id"], row["retail_price"])
                distinct_prices[key] = distinct_prices.get(key, 0) + 1
            for (rack_id, price), count in distinct_prices.items():
                observation_objects.append(FuelPriceObservation(
                    station=saved_stations[opis_id],
                    rack_id=rack_id,
                    retail_price=price,
                    source_row_count=count,
                ))

        FuelPriceObservation.objects.bulk_create(observation_objects, batch_size=1000)
        self.stdout.write(self.style.SUCCESS(
            f"Imported {len(station_ids):,} stations and {len(observation_objects):,} distinct price observations "
            f"from {source_rows:,} rows. Identified {duplicate_rows:,} exact duplicate source rows."
        ))
        self.stdout.write(
            "Reference price = median of distinct rack/price observations; source timestamps were not provided."
        )
