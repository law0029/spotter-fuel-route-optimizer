from django.test import TestCase
from rest_framework.test import APIClient

from .optimizer import NoFeasibleRoute, optimize_fuel_stops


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

    def test_chooses_cheapest_reachable_first_stop(self):
        result = optimize_fuel_stops(
            self.route, 690,
            [station(1, 3.5, 3.00), station(2, 6.8, 2.50)],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        self.assertEqual(len(result["stops"]), 1)
        self.assertEqual(result["stops"][0]["opis_id"], "2")
        self.assertGreater(result["stops"][0]["gallons_to_purchase"], 0)

    def test_multiple_stops_make_long_route_feasible(self):
        result = optimize_fuel_stops(
            self.route, 1200,
            [station(1, 4.0, 3.20), station(2, 7.2, 3.00),
             station(3, 10.8, 2.90), station(4, 14.0, 3.10)],
            max_range_miles=500, mpg=10, max_detour_miles=2,
        )
        self.assertGreaterEqual(len(result["stops"]), 2)
        self.assertTrue(all(stop["gallons_to_purchase"] <= 50 for stop in result["stops"]))

    def test_rejects_route_without_geocoded_stations(self):
        with self.assertRaises(NoFeasibleRoute):
            optimize_fuel_stops(self.route, 900, [], max_range_miles=500, mpg=10)

    def test_ignores_station_outside_detour_limit(self):
        with self.assertRaises(NoFeasibleRoute):
            optimize_fuel_stops(
                self.route, 900, [station(1, 6.0, 2.00, latitude=2.0)],
                max_range_miles=500, mpg=10, max_detour_miles=5,
            )


class HealthApiTests(TestCase):
    def test_health_endpoint(self):
        response = APIClient().get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "ok")

    def test_route_endpoint_validates_required_fields(self):
        response = APIClient().post("/api/routes/optimize/", {}, format="json")
        self.assertEqual(response.status_code, 400)
