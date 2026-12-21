"""Local city lookup and cached OSRM routing adapter."""
import hashlib
import json
import re
import threading
import time
import unicodedata

import requests
from django.conf import settings
from django.core.cache import cache

from .models import FuelStation, GeocodeCache


class ExternalServiceError(Exception):
    pass


class LocationNotFound(ExternalServiceError):
    """The supplied place is not present in the local US city/station index."""
    pass


_provider_locks = {"osrm": threading.Lock()}
_last_request_at = {"osrm": 0.0}


def _throttle(provider, minimum_interval=1.05):
    # Serialises requests in this process. Use a shared cache/Redis lock when
    # running multiple application workers against a public demo provider.
    with _provider_locks[provider]:
        elapsed = time.monotonic() - _last_request_at[provider]
        if elapsed < minimum_interval:
            time.sleep(minimum_interval - elapsed)
        _last_request_at[provider] = time.monotonic()


STATE_NAME_TO_CODE = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR",
    "CALIFORNIA": "CA", "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID",
    "ILLINOIS": "IL", "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS",
    "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD",
    "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS",
    "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK",
    "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC",
    "SOUTH DAKOTA": "SD", "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT",
    "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA", "WEST VIRGINIA": "WV",
    "WISCONSIN": "WI", "WYOMING": "WY", "DISTRICT OF COLUMBIA": "DC",
}

def _normalize_place(value):
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", ascii_value.casefold()).strip()


CITY_ALIASES = {
    ("new york", "ny"): "New York City",
    ("nyc", "ny"): "New York City",
}

def geocode_address(query):
    """Resolve a US city locally from the imported GeoNames populated-place index.

    This avoids two external geocoding calls per trip. The coordinate is a
    city centroid and is explicitly returned as approximate.
    """
    normalized = " ".join(query.strip().lower().split())
    if not normalized:
        raise LocationNotFound("Enter a US city and state, for example Dallas, TX.")

    cached = GeocodeCache.objects.filter(normalized_query=normalized).first()
    if cached:
        return {
            "latitude": cached.latitude, "longitude": cached.longitude,
            "display_name": cached.display_name, "cached": True,
            "coordinate_precision": "approximate",
        }

    parts = [part.strip() for part in query.rsplit(",", 1)]
    if len(parts) != 2:
        raise LocationNotFound("Use a US city and two-letter state code, for example Dallas, TX.")
    city, state_name = parts[0], parts[1].upper()
    state = STATE_NAME_TO_CODE.get(state_name, state_name)
    if len(state) != 2 or not state.isalpha():
        raise LocationNotFound("Use a valid US state code, for example Dallas, TX.")

    canonical_city = CITY_ALIASES.get((_normalize_place(city), state.lower()), city)
    canonical_query = f"{_normalize_place(canonical_city)}, {state.lower()}"
    city_cached = GeocodeCache.objects.filter(normalized_query=canonical_query).first()
    if city_cached:
        if normalized != canonical_query:
            GeocodeCache.objects.update_or_create(
                normalized_query=normalized,
                defaults={
                    "latitude": city_cached.latitude,
                    "longitude": city_cached.longitude,
                    "display_name": city_cached.display_name,
                    "provider": city_cached.provider,
                },
            )
        return {
            "latitude": city_cached.latitude,
            "longitude": city_cached.longitude,
            "display_name": city_cached.display_name,
            "cached": True,
            "coordinate_precision": "approximate",
        }

    city_stations = FuelStation.objects.filter(
        city__iexact=canonical_city, state__iexact=state,
        latitude__isnull=False, longitude__isnull=False,
    )
    station = city_stations.filter(
        coordinate_precision=FuelStation.CoordinatePrecision.APPROXIMATE
    ).order_by("opis_id").first() or city_stations.order_by("opis_id").first()
    if station is None:
        raise LocationNotFound(
            f"'{query}' was not found in the local US city index. Check the city and state spelling."
        )

    display_name = f"{station.city}, {station.state}, USA"
    defaults = {
        "latitude": station.latitude, "longitude": station.longitude,
        "display_name": display_name, "provider": "GeoNames local city index",
    }
    GeocodeCache.objects.update_or_create(normalized_query=canonical_query, defaults=defaults)
    if normalized != canonical_query:
        GeocodeCache.objects.update_or_create(normalized_query=normalized, defaults=defaults)
    return {
        "latitude": station.latitude, "longitude": station.longitude,
        "display_name": display_name, "cached": False,
        "coordinate_precision": "approximate",
    }


def get_driving_route(origin, destination):
    # Cache identity is geographic, not metadata-dependent: the geocoder's
    # cached flag/display name must not cause a duplicate OSRM request.
    coordinates_key = [
        [origin["latitude"], origin["longitude"]],
        [destination["latitude"], destination["longitude"]],
    ]
    cache_key = "osrm-route-" + hashlib.sha256(
        json.dumps(coordinates_key, separators=(",", ":")).encode()
    ).hexdigest()
    cached = cache.get(cache_key)
    if cached:
        return cached

    base_url = getattr(settings, "OSRM_BASE_URL", "https://router.project-osrm.org")
    coordinates = (
        f"{origin['longitude']},{origin['latitude']};"
        f"{destination['longitude']},{destination['latitude']}"
    )
    _throttle("osrm")
    try:
        response = requests.get(
            f"{base_url.rstrip('/')}/route/v1/driving/{coordinates}",
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": "SpotterFuelOptimizer/1.0"},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExternalServiceError(f"Routing service unavailable: {exc}") from exc

    routes = payload.get("routes") or []
    if payload.get("code") != "Ok" or not routes:
        raise ExternalServiceError("No driving route was found for those locations.")

    try:
        route = routes[0]
        result = {
            "distance_miles": route["distance"] / 1609.344,
            "duration_minutes": route["duration"] / 60,
            "geometry": route["geometry"],
        }
        if len(result["geometry"].get("coordinates", [])) < 2:
            raise ValueError("Route geometry is incomplete.")
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ExternalServiceError("Routing service returned an invalid route.") from exc
    cache.set(cache_key, result, timeout=60 * 60 * 6)
    return result
