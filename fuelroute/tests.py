from pathlib import Path
from unittest.mock import patch
import tempfile

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from .models import FuelPriceObservation, FuelStation, GeocodeCache
from .optimizer import NoFeasibleRoute, optimize_fuel_stops
from .services import LocationNotFound, geocode_address


def station(opis_id, longitude, price, latitude=0.0):
    return {
        "opis_id": str(opis_id), "name": f"Truck stop {opis_id}",
        "address": "Interstate exit", "city": "Test City", "state": "TX",
        "latitude": latitude, "longitude": longitude, "reference_price": price,
        "coordinate_precision": "exact",
    }


class FuelOptimizerTests(TestCase):
    route = [[0.0, 0.0], [10.0, 0.0]]

    def test_no_stop_when_initial_tank_covers_route(self):
        result = optimize_fuel_stops(self.route, 300, [], max_range_miles=500, mpg=10)
        self.assertEqual(result["stops"], [])
        self.assertEqual(result["estimated_gallons_to_purchase"], 0)
        self.assertIsNone(result["estimated_total_trip_fuel_cost"])

    def test_short_route_reports_total_fuel_cost_without_refuelling(self):
        result = optimize_fuel_stops(
            self.route, 300, [station(9, 1.0, 2.50)],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        self.assertEqual(result["stops"], [])
        self.assertEqual(result["total_trip_fuel_gallons"], 30)
        self.assertEqual(result["estimated_initial_fuel_cost"], 75.0)
        self.assertEqual(result["estimated_total_trip_fuel_cost"], 75.0)

    def test_chooses_cheapest_reachable_first_stop(self):
        result = optimize_fuel_stops(
            self.route, 690,
            [station(1, 3.5, 3.00), station(2, 6.8, 2.50)],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        self.assertEqual(len(result["stops"]), 1)
        self.assertEqual(result["stops"][0]["opis_id"], "2")
        self.assertGreater(result["stops"][0]["gallons_to_purchase"], 0)
        self.assertAlmostEqual(result["initial_fuel_consumed_before_first_stop_gallons"], 46.9, places=1)
        self.assertEqual(result["starting_tank_gallons"], 50.0)
        self.assertAlmostEqual(result["estimated_initial_fuel_cost"], 125.0, places=2)

    def test_multiple_stops_make_long_route_feasible(self):
        long_route = [[0.0, 0.0], [17.36, 0.0]]
        result = optimize_fuel_stops(
            long_route, 1200,
            [station(1, 4.0, 3.20), station(2, 7.2, 3.00),
             station(3, 10.8, 2.90), station(4, 14.0, 3.10)],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        self.assertGreaterEqual(len(result["stops"]), 2)
        self.assertTrue(all(2 <= stop["gallons_to_purchase"] <= 50 for stop in result["stops"]))
        self.assertTrue(all(stop["next_leg_miles"] <= 500 for stop in result["stops"]))
        for stop in result["stops"]:
            self.assertLessEqual(stop["range_after_refuelling_miles"], 500.0 + 1e-6)
            self.assertAlmostEqual(
                stop["fuel_after_refuelling_gallons"] - stop["fuel_on_arrival_gallons"],
                stop["gallons_to_purchase"], places=2,
            )
            self.assertGreaterEqual(stop["range_after_refuelling_miles"] + 1e-6, stop["next_leg_miles"])
        self.assertAlmostEqual(
            result["estimated_total_trip_fuel_cost"],
            result["total_estimated_purchase_cost"] + result["estimated_initial_fuel_cost"],
            places=2,
        )

    def test_buys_extra_at_cheaper_station_to_reduce_expensive_next_stop(self):
        route = [[0.0, 0.0], [17.36, 0.0]]
        result = optimize_fuel_stops(
            route, 1200,
            [
                station(11, 4.0, 2.00),
                station(12, 5.8, 3.00),
                station(13, 11.6, 2.50),
            ],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        # Fuel-state DP buys extra at the cheap first station and carries it
        # through the expensive second station instead of assuming an empty tank.
        self.assertEqual(
            [stop["opis_id"] for stop in result["stops"]],
            ["11", "12", "13"],
        )
        self.assertAlmostEqual(result["stops"][0]["gallons_to_purchase"], 27.6, delta=0.2)
        self.assertAlmostEqual(result["stops"][1]["gallons_to_purchase"], 2.4, delta=0.3)
        self.assertAlmostEqual(result["stops"][2]["gallons_to_purchase"], 40.0, delta=0.2)
        self.assertAlmostEqual(result["total_estimated_purchase_cost"], 162.4, delta=1.0)
        self.assertEqual(result["stop_penalty_dollars"], 5.0)

    def test_detour_distance_does_not_hide_a_later_feasible_station(self):
        long_route = [[0.0, 0.0], [17.36, 0.0]]
        result = optimize_fuel_stops(
            long_route, 1200,
            [
                station(1, 2.9, 3.00),
                station(2, 8.7, 3.10),
                station(3, 15.8, 2.80, latitude=0.217),
                station(4, 15.82, 2.90),
            ],
            max_range_miles=500, mpg=10, max_detour_miles=20,
        )
        self.assertGreaterEqual(len(result["stops"]), 3)
        self.assertEqual(result["stops"][-1]["opis_id"], "4")

    def test_rejects_route_without_geocoded_stations(self):
        with self.assertRaises(NoFeasibleRoute):
            optimize_fuel_stops(self.route, 900, [], max_range_miles=500, mpg=10)

    def test_ignores_station_outside_detour_limit(self):
        with self.assertRaises(NoFeasibleRoute):
            optimize_fuel_stops(
                self.route, 900, [station(1, 6.0, 2.00, latitude=2.0)],
                max_range_miles=500, mpg=10, max_detour_miles=5,
            )


class FuelImportTests(TestCase):
    def test_geonames_city_index_imports_and_resolves_full_state_names(self):
        content = (
            "city,state,latitude,longitude,population,geoname_id\n"
            "New York City,NY,40.71427,-74.00597,8804190,5128581\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "us-cities.csv"
            csv_path.write_text(content, encoding="utf-8")
            call_command("import_geonames_city_index", str(csv_path), verbosity=0)

        from .services import geocode_address
        result = geocode_address("New York, New York")
        self.assertEqual(result["latitude"], 40.71427)
        self.assertEqual(result["longitude"], -74.00597)
        self.assertEqual(result["coordinate_precision"], "approximate")
        self.assertTrue(GeocodeCache.objects.filter(normalized_query="new york, new york").exists())
        alias_result = geocode_address("NYC, NY")
        self.assertEqual(alias_result["latitude"], 40.71427)
        self.assertTrue(GeocodeCache.objects.filter(normalized_query="nyc, ny").exists())

    def test_import_deduplicates_exact_rows_and_preserves_distinct_prices(self):
        content = (
            "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,Retail Price\n"
            "100,Test Stop,I-10 EXIT 1,Sample City,TX,1,3.0000\n"
            "100,Test Stop,I-10 EXIT 1,Sample City,TX,1,3.0000\n"
            "100,Test Stop,I-10 EXIT 1,Sample City,TX,1,3.5000\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            csv_path = Path(directory) / "prices.csv"
            csv_path.write_text(content, encoding="utf-8")
            call_command("import_fuel_prices", str(csv_path), verbosity=0)

        fuel_station = FuelStation.objects.get(opis_id="100")
        self.assertEqual(fuel_station.observation_count, 2)
        self.assertEqual(float(fuel_station.reference_price), 3.25)
        self.assertEqual(FuelPriceObservation.objects.count(), 2)
        repeated = FuelPriceObservation.objects.get(retail_price="3.000000")
        self.assertEqual(repeated.source_row_count, 2)


class HealthApiTests(TestCase):
    def test_health_endpoint(self):
        response = APIClient().get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "ok")

    def test_route_endpoint_validates_required_fields(self):
        response = APIClient().post("/api/routes/optimize/", {}, format="json")
        self.assertEqual(response.status_code, 400)



class RouteApiIntegrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        FuelStation.objects.create(
            opis_id="1001",
            name="Budget Truck Stop",
            address="I-20 Exit 10",
            city="Sample City",
            state="TX",
            latitude=0.0,
            longitude=6.8,
            coordinate_source="test fixture",
            coordinate_precision=FuelStation.CoordinatePrecision.EXACT,
            reference_price="2.500000",
        )

    @patch("fuelroute.views.get_driving_route")
    @patch("fuelroute.views.geocode_address")
    def test_route_api_returns_route_stop_and_cost(self, geocode, driving_route):
        geocode.side_effect = [
            {"latitude": 0.0, "longitude": 0.0, "display_name": "Dallas, TX", "cached": True},
            {"latitude": 0.0, "longitude": 10.0, "display_name": "Houston, TX", "cached": True},
        ]
        driving_route.return_value = {
            "distance_miles": 690.0,
            "duration_minutes": 600.0,
            "geometry": {"type": "LineString", "coordinates": [[0.0, 0.0], [10.0, 0.0]]},
        }

        response = self.client.post(
            "/api/routes/optimize/",
            {"start": "Dallas, TX", "destination": "Houston, TX"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["route"]["distance_miles"], 690.0)
        self.assertEqual(response.data["vehicle"]["max_range_miles"], 500.0)
        self.assertEqual(response.data["vehicle"]["mpg"], 10.0)
        self.assertEqual(response.data["vehicle"]["tank_capacity_gallons"], 50.0)
        self.assertEqual(len(response.data["optimization"]["stops"]), 1)
        self.assertEqual(response.data["optimization"]["stops"][0]["opis_id"], "1001")
        self.assertGreater(response.data["optimization"]["total_estimated_purchase_cost"], 0)
        stop = response.data["optimization"]["stops"][0]
        self.assertIn("fuel_on_arrival_gallons", stop)
        self.assertIn("fuel_after_refuelling_gallons", stop)
        self.assertGreaterEqual(stop["range_after_refuelling_miles"], stop["next_leg_miles"])
        self.assertGreater(response.data["optimization"]["estimated_total_trip_fuel_cost"], 0)
        self.assertEqual(geocode.call_count, 2)
        driving_route.assert_called_once()
        self.assertIn("performance_ms", response.data)
        self.assertTrue(response.data["map_url"].startswith("https://www.google.com/maps/dir/?"))
        self.assertIn("waypoints=", response.data["map_url"])


    def test_local_city_lookup_uses_station_coordinates_without_external_geocoder(self):
        result = geocode_address("Sample City, TX")
        self.assertEqual(result["latitude"], 0.0)
        self.assertEqual(result["longitude"], 6.8)
        self.assertEqual(result["coordinate_precision"], "approximate")

    def test_full_state_name_resolves_locally(self):
        result = geocode_address("Sample City, Texas")
        self.assertEqual(result["latitude"], 0.0)
        self.assertEqual(result["longitude"], 6.8)
        self.assertEqual(result["coordinate_precision"], "approximate")
    def test_unknown_city_is_a_client_error(self):
        with patch("fuelroute.views.geocode_address", side_effect=LocationNotFound("Unknown US city.")):
            response = self.client.post(
                "/api/routes/optimize/",
                {"start": "Not A City, ZZ", "destination": "Sample City, TX"},
                format="json",
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Unknown US city", response.data["error"])

    def test_route_api_rejects_missing_start_and_destination(self):
        response = self.client.post("/api/routes/optimize/", {"start": "Dallas, TX"}, format="json")
        self.assertEqual(response.status_code, 400)


class RouteCacheTests(TestCase):
    @patch("fuelroute.services._throttle")
    @patch("fuelroute.services.cache.set")
    @patch("fuelroute.services.cache.get")
    @patch("fuelroute.services.requests.get")
    def test_route_cache_key_uses_only_coordinates(self, request_get, cache_get, cache_set, throttle):
        from .services import get_driving_route
        cached_route = {
            "distance_miles": 100.0, "duration_minutes": 90.0,
            "geometry": {"type": "LineString", "coordinates": [[-96.8, 32.8], [-95.3, 29.7]]},
        }
        response = request_get.return_value
        response.json.return_value = {"code": "Ok", "routes": [{
            "distance": 160934.4, "duration": 5400,
            "geometry": cached_route["geometry"],
        }]}
        response.raise_for_status.return_value = None
        cache_get.side_effect = [None, cached_route]
        origin = {"latitude": 32.8, "longitude": -96.8, "cached": False}
        destination = {"latitude": 29.7, "longitude": -95.3, "cached": False}
        first = get_driving_route(origin, destination)
        second = get_driving_route({**origin, "cached": True}, {**destination, "cached": True})
        self.assertEqual(first, second)
        request_get.assert_called_once()
        self.assertEqual(cache_set.call_count, 1)
        self.assertEqual(cache_get.call_args_list[0].args, cache_get.call_args_list[1].args)
