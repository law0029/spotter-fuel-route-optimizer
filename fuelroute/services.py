"""External geocoding and routing adapters with caching and request throttling."""
import hashlib
import json
import threading
import time
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.core.cache import cache

from .models import GeocodeCache


class ExternalServiceError(Exception):
    pass


_provider_locks = {"nominatim": threading.Lock(), "osrm": threading.Lock()}
_last_request_at = {"nominatim": 0.0, "osrm": 0.0}


def _throttle(provider, minimum_interval=1.05):
    # Serialises requests in this process. Use a shared cache/Redis lock when
    # running multiple application workers against a public demo provider.
    with _provider_locks[provider]:
        elapsed = time.monotonic() - _last_request_at[provider]
        if elapsed < minimum_interval:
            time.sleep(minimum_interval - elapsed)
        _last_request_at[provider] = time.monotonic()


def geocode_address(query):
    normalized = " ".join(query.strip().lower().split())
    if not normalized:
        raise ExternalServiceError("A location is required.")
    cached = GeocodeCache.objects.filter(normalized_query=normalized).first()
    if cached:
        return {
            "latitude": cached.latitude,
            "longitude": cached.longitude,
            "display_name": cached.display_name,
            "cached": True,
        }

    base_url = getattr(settings, "GEOCODER_BASE_URL", "https://nominatim.openstreetmap.org")
    user_agent = getattr(
        settings, "GEOCODER_USER_AGENT",
        "SpotterFuelOptimizer/1.0 (assessment project; replace contact email)",
    )
    _throttle("nominatim")
    try:
        response = requests.get(
            f"{base_url.rstrip('/')}/search",
            params={"q": query, "format": "jsonv2", "limit": 1, "countrycodes": "us"},
            headers={"User-Agent": user_agent},
            timeout=12,
        )
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExternalServiceError(f"Geocoding service unavailable: {exc}") from exc

    if not results:
        raise ExternalServiceError(f"Could not locate '{query}'. Include city and state.")

    try:
        result = results[0]
        latitude, longitude = float(result["lat"]), float(result["lon"])
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise ExternalServiceError("Geocoding service returned an invalid location.") from exc
    GeocodeCache.objects.update_or_create(
        normalized_query=normalized,
        defaults={
            "latitude": latitude,
            "longitude": longitude,
            "display_name": result.get("display_name", "")[:500],
            "provider": "nominatim",
        },
    )
    return {
        "latitude": latitude,
        "longitude": longitude,
        "display_name": result.get("display_name", query),
        "cached": False,
    }


def get_driving_route(origin, destination):
    cache_key = "osrm-route-" + hashlib.sha256(
        json.dumps([origin, destination], sort_keys=True).encode()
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
