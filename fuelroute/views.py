from math import cos, radians
import time
from urllib.parse import urlencode

from django.db.models import Count
from django.shortcuts import render
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import FuelPriceObservation, FuelStation
from .optimizer import NoFeasibleRoute, optimize_fuel_stops
from .serializers import RouteRequestSerializer
from .services import ExternalServiceError, LocationNotFound, geocode_address, get_driving_route


MAX_RANGE_MILES = 500.0
FUEL_EFFICIENCY_MPG = 10.0
MAX_STATION_DETOUR_MILES = 15.0


def home(request):
    return render(request, "index.html")


@api_view(["GET"])
def health(request):
    return Response({"status": "ok", "service": "spotter-fuel-route-optimizer"})


@api_view(["GET"])
def station_stats(request):
    total = FuelStation.objects.count()
    geocoded = FuelStation.objects.filter(latitude__isnull=False, longitude__isnull=False).count()
    return Response({
        "stations": total,
        "geocoded_stations": geocoded,
        "stations_missing_coordinates": total - geocoded,
        "price_observations": FuelPriceObservation.objects.count(),
        "coordinate_precision": {
            row["coordinate_precision"]: row["count"]
            for row in FuelStation.objects.values("coordinate_precision").annotate(count=Count("id"))
        },
        "price_semantics": "Reference prices are derived from untimestamped source observations; they are not live prices.",
    })


def build_map_url(origin, destination, stops=None):
    parameters = {
        "api": "1", "origin": origin["display_name"],
        "destination": destination["display_name"], "travelmode": "driving",
    }
    if stops:
        parameters["waypoints"] = "|".join(
            f"{stop['latitude']},{stop['longitude']}" for stop in stops
        )
    return "https://www.google.com/maps/dir/?" + urlencode(parameters)


@api_view(["POST"])
def optimize_route(request):
    serializer = RouteRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    request_started = time.perf_counter()

    try:
        geocode_started = time.perf_counter()
        origin = geocode_address(values["start"])
        destination = geocode_address(values["destination"])
        geocoding_ms = round((time.perf_counter() - geocode_started) * 1000, 2)

        routing_started = time.perf_counter()
        route = get_driving_route(origin, destination)
        routing_ms = round((time.perf_counter() - routing_started) * 1000, 2)
    except LocationNotFound as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except ExternalServiceError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    coordinates = route["geometry"]["coordinates"]
    detour = MAX_STATION_DETOUR_MILES
    lat_pad = detour / 69.0
    max_abs_lat = max(abs(point[1]) for point in coordinates)
    lon_pad = detour / max(1.0, 69.0 * cos(radians(max_abs_lat)))
    min_lat = min(point[1] for point in coordinates) - lat_pad
    max_lat = max(point[1] for point in coordinates) + lat_pad
    min_lon = min(point[0] for point in coordinates) - lon_pad
    max_lon = max(point[0] for point in coordinates) + lon_pad

    station_query_started = time.perf_counter()
    stations = list(FuelStation.objects.filter(
        latitude__isnull=False,
        longitude__isnull=False,
        reference_price__isnull=False,
        latitude__gte=min_lat,
        latitude__lte=max_lat,
        longitude__gte=min_lon,
        longitude__lte=max_lon,
    ).values(
        "opis_id", "name", "address", "city", "state", "latitude", "longitude",
        "reference_price", "coordinate_precision",
    ))
    station_query_ms = round((time.perf_counter() - station_query_started) * 1000, 2)

    optimization_started = time.perf_counter()
    try:
        result = optimize_fuel_stops(
            route_coordinates=coordinates,
            route_distance_miles=route["distance_miles"],
            stations=stations,
            max_range_miles=MAX_RANGE_MILES,
            mpg=FUEL_EFFICIENCY_MPG,
            initial_fuel_fraction=1.0,
            max_detour_miles=detour,
        )
    except (NoFeasibleRoute, ValueError) as exc:
        return Response({
            "error": str(exc),
            "map_url": build_map_url(origin, destination),
            "route": {
                "distance_miles": round(route["distance_miles"], 2),
                "duration_minutes": round(route["duration_minutes"], 1),
                "geometry": route["geometry"],
            },
            "station_coverage": {
                "candidate_stations": len(stations),
                "message": "Import the supplied data and enrich station coordinates before optimising stops.",
            },
            "performance_ms": {
                "geocoding": geocoding_ms,
                "routing": routing_ms,
                "station_query": station_query_ms,
                "optimisation": round((time.perf_counter() - optimization_started) * 1000, 2),
                "total": round((time.perf_counter() - request_started) * 1000, 2),
            },
        }, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

    optimisation_ms = round((time.perf_counter() - optimization_started) * 1000, 2)
    approximate_count = sum(
        1 for stop in result["stops"]
        if stop["coordinate_precision"] != FuelStation.CoordinatePrecision.EXACT
    )
    map_url = build_map_url(origin, destination, result["stops"])

    return Response({
        "map_url": map_url,
        "origin": {"query": values["start"], **origin},
        "destination": {"query": values["destination"], **destination},
        "route": {
            "distance_miles": round(route["distance_miles"], 2),
            "duration_minutes": round(route["duration_minutes"], 1),
            "geometry": route["geometry"],
        },
        "vehicle": {
            "max_range_miles": MAX_RANGE_MILES,
            "mpg": FUEL_EFFICIENCY_MPG,
            "tank_capacity_gallons": round(MAX_RANGE_MILES / FUEL_EFFICIENCY_MPG, 2),
            "initial_fuel_fraction": 1.0,
        },
        "optimization": result,
        "data_quality": {
            "price_basis": "Median of source price observations; no source timestamp was provided.",
            "approximate_coordinate_stops": approximate_count,
            "station_candidates_evaluated": result["candidate_station_count"],
        },
        "attribution": "Routing: OSRM. Map data: OpenStreetMap contributors.",
        "performance_ms": {
            "geocoding": geocoding_ms,
            "routing": routing_ms,
            "station_query": station_query_ms,
            "optimisation": optimisation_ms,
            "total": round((time.perf_counter() - request_started) * 1000, 2),
        },
    })
