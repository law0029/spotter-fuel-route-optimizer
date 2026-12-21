"""Route projection and minimum-cost feasible refuelling path selection."""
from math import ceil, cos, radians, sin, asin, sqrt, inf

import numpy as np


EARTH_RADIUS_MILES = 3958.7613


class NoFeasibleRoute(Exception):
    pass


def haversine_miles(lat1, lon1, lat2, lon2):
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * asin(sqrt(min(1.0, a)))


def _route_measurements(route_coordinates, route_distance_miles):
    if len(route_coordinates) < 2:
        raise ValueError("Route geometry must contain at least two coordinates.")
    # Full OSRM geometry can contain many thousands of vertices. A 1,500-point
    # projection line keeps station matching bounded while retaining useful
    # approximately mile-scale corridor precision for the default detour threshold.
    if len(route_coordinates) > 1500:
        stride = ceil((len(route_coordinates) - 1) / 1499)
        sampled = list(route_coordinates[::stride])
        if sampled[-1] != route_coordinates[-1]:
            sampled.append(route_coordinates[-1])
        route_coordinates = sampled

    cumulative = [0.0]
    segments = []
    for a, b in zip(route_coordinates, route_coordinates[1:]):
        segment_length = haversine_miles(a[1], a[0], b[1], b[0])
        scale_x = cos(radians((a[1] + b[1]) / 2))
        ax, ay = a[0] * scale_x, a[1]
        dx, dy = (b[0] - a[0]) * scale_x, b[1] - a[1]
        denominator = dx * dx + dy * dy
        segments.append((
            ax, ay, dx, dy, denominator, scale_x,
            cumulative[-1], segment_length,
        ))
        cumulative.append(cumulative[-1] + segment_length)

    if cumulative[-1] <= 0:
        raise ValueError("Route geometry has zero length.")
    return segments, route_distance_miles / cumulative[-1]


def project_stations(route_segments, route_scale, stations, batch_size=64):
    """Vectorised station-to-route projection, processed in bounded batches."""
    if not stations:
        return []

    segments = np.asarray(route_segments, dtype=np.float64)
    ax, ay, dx, dy, denominator, scale_x, segment_start, segment_length = segments.T
    valid = [
        station for station in stations
        if station.get("latitude") is not None
        and station.get("longitude") is not None
        and station.get("reference_price") is not None
    ]
    projected = []

    for start in range(0, len(valid), batch_size):
        batch = valid[start:start + batch_size]
        lons = np.asarray([float(item["longitude"]) for item in batch])[:, None]
        lats = np.asarray([float(item["latitude"]) for item in batch])[:, None]
        px = lons * scale_x[None, :]
        py = lats
        numerator = (
            (px - ax[None, :]) * dx[None, :]
            + (py - ay[None, :]) * dy[None, :]
        )
        fractions = np.zeros_like(numerator)
        np.divide(numerator, denominator[None, :], out=fractions, where=denominator[None, :] != 0)
        np.clip(fractions, 0.0, 1.0, out=fractions)

        projected_x = ax[None, :] + fractions * dx[None, :]
        projected_y = ay[None, :] + fractions * dy[None, :]
        delta_x = (px - projected_x) * 69.172
        delta_y = (py - projected_y) * 69.0
        distance_squared = delta_x * delta_x + delta_y * delta_y

        best_indices = np.argmin(distance_squared, axis=1)
        rows = np.arange(len(batch))
        best_fractions = fractions[rows, best_indices]
        offsets = (
            segment_start[best_indices]
            + best_fractions * segment_length[best_indices]
        ) * route_scale
        laterals = np.sqrt(distance_squared[rows, best_indices])

        for station, offset, lateral in zip(batch, offsets, laterals):
            projected.append((station, float(offset), float(lateral)))

    return projected


def optimize_fuel_stops(
    route_coordinates,
    route_distance_miles,
    stations,
    max_range_miles=500.0,
    mpg=10.0,
    initial_fuel_fraction=1.0,
    max_detour_miles=15.0,
):
    """Minimise fuel spend using a full-tank, cheaper-station look-ahead strategy."""
    if max_range_miles <= 0 or mpg <= 0:
        raise ValueError("Range and MPG must be positive.")
    if not 0 < initial_fuel_fraction <= 1:
        raise ValueError("initial_fuel_fraction must be greater than 0 and at most 1.")
    if max_detour_miles < 0:
        raise ValueError("max_detour_miles cannot be negative.")

    route_segments, route_scale = _route_measurements(
        route_coordinates, route_distance_miles
    )
    initial_range = max_range_miles * initial_fuel_fraction
    candidates = []
    for station, offset, lateral in project_stations(route_segments, route_scale, stations):
        if lateral > max_detour_miles:
            continue
        candidate = dict(station)
        candidate["_offset"] = offset
        candidate["_lateral"] = lateral
        candidate["_price"] = float(station["reference_price"])
        candidates.append(candidate)

    candidates.sort(key=lambda item: (item["_offset"], item["_price"]))
    for index, station in enumerate(candidates):
        station["_index"] = index

    if route_distance_miles <= initial_range:
        trip_gallons = route_distance_miles / mpg
        origin_proxy = min(
            candidates,
            key=lambda item: item["_offset"] + item["_lateral"],
            default=None,
        )
        initial_price = origin_proxy["_price"] if origin_proxy else None
        initial_cost = round(trip_gallons * initial_price, 2) if initial_price is not None else None
        return {
            "stops": [],
            "total_estimated_purchase_cost": 0.0,
            "estimated_gallons_to_purchase": 0.0,
            "total_trip_fuel_gallons": round(trip_gallons, 3),
            "estimated_trip_distance_miles": round(route_distance_miles, 2),
            "starting_tank_gallons": round(max_range_miles / mpg * initial_fuel_fraction, 3),
            "initial_fuel_consumed_before_first_stop_gallons": round(trip_gallons, 3),
            "estimated_initial_fuel_cost": initial_cost,
            "initial_fuel_reference_price_per_gallon": round(initial_price, 4) if initial_price is not None else None,
            "initial_fuel_price_basis": (
                "Nearest route-corridor station reference price used as a proxy for fuel already in the tank."
                if origin_proxy else "Unavailable: no priced, geocoded station in the route corridor."
            ),
            "estimated_total_trip_fuel_cost": initial_cost,
            "candidate_station_count": len(candidates),
        }

    # The starting tank is already full. Select the cheapest station reachable
    # before the first refill; no fuel is purchased at the origin.
    first_reachable = [
        station for station in candidates
        if station["_offset"] + station["_lateral"] <= initial_range
    ]
    if not first_reachable:
        raise NoFeasibleRoute(
            "No priced station can be reached with the starting tank. "
            "More complete station coordinates are required."
        )
    current = min(
        first_reachable,
        key=lambda item: (item["_price"], item["_offset"] + item["_lateral"]),
    )
    initial_distance = current["_offset"] + current["_lateral"]
    fuel_range = initial_range - initial_distance
    initial_price = current["_price"]
    total_distance = initial_distance
    stops = []
    max_iterations = len(candidates) + 1
    reached_destination = False

    for _ in range(max_iterations):
        destination_leg = route_distance_miles - current["_offset"] + current["_lateral"]
        if destination_leg <= fuel_range:
            total_distance += destination_leg
            fuel_range -= destination_leg
            reached_destination = True
            break

        future = []
        for station in candidates[current["_index"] + 1:]:
            route_delta = station["_offset"] - current["_offset"]
            if route_delta > max_range_miles:
                break
            leg = route_delta + current["_lateral"] + station["_lateral"]
            if leg <= max_range_miles:
                future.append((station, leg))

        cheaper = [
            (station, leg) for station, leg in future
            if station["_price"] < current["_price"]
        ]

        if cheaper:
            # If a cheaper station is reachable on a full tank, buy only
            # enough here to reach the cheapest one.
            target, leg = min(
                cheaper,
                key=lambda item: (item[0]["_price"], item[1], item[0]["_offset"]),
            )
            purchase_range = max(0.0, leg - fuel_range)
            gallons = purchase_range / mpg
            if gallons > 1e-9:
                stops.append((current, gallons, leg, fuel_range, fuel_range + purchase_range))
                fuel_range += purchase_range
            fuel_range -= leg
            total_distance += leg
            current = target
            continue

        # No cheaper station is reachable. Fill here and travel to the
        # furthest reachable station, unless the destination is closer.
        if destination_leg <= max_range_miles:
            purchase_range = max(0.0, destination_leg - fuel_range)
            gallons = purchase_range / mpg
            if gallons > 1e-9:
                stops.append((current, gallons, destination_leg, fuel_range, fuel_range + purchase_range))
                fuel_range += purchase_range
            fuel_range -= destination_leg
            total_distance += destination_leg
            reached_destination = True
            break

        if not future:
            raise NoFeasibleRoute(
                "No sequence of available stations can complete the route within "
                "the vehicle range. Increase station coverage or the route corridor."
            )

        target, leg = max(
            future,
            key=lambda item: (item[0]["_offset"], -item[0]["_price"]),
        )
        purchase_range = max(0.0, max_range_miles - fuel_range)
        gallons = purchase_range / mpg
        if gallons > 1e-9:
            stops.append((current, gallons, leg, fuel_range, fuel_range + purchase_range))
            fuel_range += purchase_range
        fuel_range -= leg
        total_distance += leg
        current = target
    else:
        raise NoFeasibleRoute("Fuel-stop planning exceeded the available station sequence.")

    if not reached_destination:
        raise NoFeasibleRoute("The selected fuel stops do not leave enough range to reach the destination.")

    output_stops = []
    for station, gallons, next_leg, arrival_range, departure_range in stops:
        output_stops.append({
            "opis_id": str(station["opis_id"]),
            "name": station["name"],
            "address": station.get("address", ""),
            "city": station["city"],
            "state": station["state"],
            "latitude": float(station["latitude"]),
            "longitude": float(station["longitude"]),
            "reference_price_per_gallon": round(float(station["_price"]), 4),
            "coordinate_precision": station.get("coordinate_precision", "unknown"),
            "distance_from_route_miles": round(float(station["_lateral"]), 2),
            "distance_from_start_miles": round(float(station["_offset"]), 2),
            "fuel_on_arrival_gallons": round(float(arrival_range / mpg), 3),
            "fuel_after_refuelling_gallons": round(float(departure_range / mpg), 3),
            "range_on_arrival_miles": round(float(arrival_range), 2),
            "range_after_refuelling_miles": round(float(departure_range), 2),
            "gallons_to_purchase": round(float(gallons), 3),
            "estimated_purchase_cost": round(float(gallons) * float(station["_price"]), 2),
            "next_leg_miles": round(float(next_leg), 2),
        })

    total_purchase_gallons = sum(item[1] for item in stops)
    total_purchase_cost = sum(
        stop["estimated_purchase_cost"] for stop in output_stops
    )
    # The first reachable station may be skipped when the starting tank can
    # reach a cheaper one. Value initial fuel at the first station where a
    # purchase is actually made, not at a station we merely passed.
    first_paid_station = stops[0][0]
    initial_distance = first_paid_station["_offset"] + first_paid_station["_lateral"]
    total_distance = initial_distance + sum(item[2] for item in stops)
    initial_price = float(first_paid_station["_price"])
    initial_gallons = max_range_miles / mpg * initial_fuel_fraction
    initial_cost = initial_gallons * initial_price
    initial_consumed_before_first_stop = initial_distance / mpg

    return {
        "stops": output_stops,
        "total_estimated_purchase_cost": round(total_purchase_cost, 2),
        "estimated_gallons_to_purchase": round(total_purchase_gallons, 3),
        "total_trip_fuel_gallons": round(total_distance / mpg, 3),
        "estimated_trip_distance_miles": round(total_distance, 2),
        "starting_tank_gallons": round(initial_gallons, 3),
        "initial_fuel_consumed_before_first_stop_gallons": round(initial_consumed_before_first_stop, 3),
        "estimated_initial_fuel_cost": round(initial_cost, 2),
        "initial_fuel_reference_price_per_gallon": round(initial_price, 4),
        "initial_fuel_price_basis": "First selected station reference price used as a proxy for fuel already in the starting tank.",
        "estimated_total_trip_fuel_cost": round(initial_cost + total_purchase_cost, 2),
        "candidate_station_count": len(candidates),
    }
