import csv
import math
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from fuelroute.models import FuelStation


class Command(BaseCommand):
    help = "Attach externally enriched station coordinates to imported OPIS station records."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", type=Path)
        parser.add_argument(
            "--default-precision",
            choices=[choice.value for choice in FuelStation.CoordinatePrecision],
            default=FuelStation.CoordinatePrecision.EXACT,
        )
        parser.add_argument("--source", default="user_supplied")

    @transaction.atomic
    def handle(self, *args, **options):
        path = options["csv_path"]
        if not path.is_file():
            raise CommandError(f"Coordinate CSV not found: {path}")

        required = {"OPIS Truckstop ID", "Latitude", "Longitude"}
        updates = []
        unknown_ids = 0
        invalid_rows = 0

        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            missing = required - set(reader.fieldnames or [])
            if missing:
                raise CommandError(
                    "Coordinate CSV is missing columns: " + ", ".join(sorted(missing))
                )
            for row_number, row in enumerate(reader, start=2):
                try:
                    opis_id = str(int(row["OPIS Truckstop ID"]))
                    latitude = float(row["Latitude"])
                    longitude = float(row["Longitude"])
                    if (
                        not math.isfinite(latitude) or not math.isfinite(longitude)
                        or not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
                    ):
                        raise ValueError("coordinates outside valid bounds")
                    precision = (
                        row.get("Coordinate Precision")
                        or options["default_precision"]
                    ).strip().lower()
                    if precision not in {
                        FuelStation.CoordinatePrecision.EXACT,
                        FuelStation.CoordinatePrecision.APPROXIMATE,
                    }:
                        raise ValueError("precision must be exact or approximate")
                except (TypeError, ValueError) as exc:
                    invalid_rows += 1
                    raise CommandError(f"Invalid coordinate at CSV row {row_number}: {exc}") from exc

                station = FuelStation.objects.filter(opis_id=opis_id).first()
                if station is None:
                    unknown_ids += 1
                    continue
                if (
                    station.coordinate_precision == FuelStation.CoordinatePrecision.EXACT
                    and precision != FuelStation.CoordinatePrecision.EXACT
                ):
                    continue
                station.latitude = latitude
                station.longitude = longitude
                station.coordinate_source = (
                    row.get("Coordinate Source") or options["source"]
                ).strip()[:80]
                station.coordinate_precision = precision
                updates.append(station)

        FuelStation.objects.bulk_update(
            updates,
            ["latitude", "longitude", "coordinate_source", "coordinate_precision"],
            batch_size=500,
        )
        self.stdout.write(self.style.SUCCESS(
            f"Updated {len(updates):,} station coordinates; "
            f"{unknown_ids:,} IDs were not in the fuel dataset."
        ))
        if invalid_rows:
            self.stdout.write(self.style.WARNING(f"Invalid rows: {invalid_rows:,}"))
