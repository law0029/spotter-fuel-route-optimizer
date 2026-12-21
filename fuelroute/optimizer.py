"""Route projection and minimum-cost feasible refuelling path selection."""
from math import ceil, cos, radians, sin, asin, sqrt, inf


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


def project_station(route_segments, route_scale, station):
    """Project a station onto precomputed route segments using local planar math."""
    lon = float(station["longitude"])
    lat = float(station["latitude"])
    best_distance_squared = inf
    best_offset = None

    for ax, ay, dx, dy, denominator, scale_x, segment_start, segment_length in route_segments:
        px, py = lon * scale_x, lat
        if denominator == 0:
            fraction = 0.0
        else:
            fraction = max(
                0.0,
                min(1.0, ((px - ax) * dx + (py - ay) * dy) / denominator),
            )
        projected_x = ax + fraction * dx
        projected_y = ay + fraction * dy
        delta_x_miles = (px - projected_x) * 69.172
        delta_y_miles = (py - projected_y) * 69.0
        distance_squared = (
            delta_x_miles * delta_x_miles + delta_y_miles * delta_y_miles
        )
        if distance_squared < best_distance_squared:
            best_distance_squared = distance_squared
            best_offset = (
                segment_start + fraction * segment_length
            ) * route_scale

    return best_offset, sqrt(best_distance_squared)


def optimize_fuel_stops(
    route_coordinates,
    route_distance_miles,
    stations,
    max_range_miles=500.0,
    mpg=10.0,
    initial_fuel_fraction=1.0,
    max_detour_miles=15.0,
):
    """Find the least-cost feasible sequence of stops.

    The first tank is treated as already purchased. At the first selected station,
    only the additional fuel needed beyond the remaining initial range is charged.
    Subsequent stops buy exactly enough fuel to reach the next selected node.
    """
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
    for station in stations:
        if station.get("latitude") is None or station.get("longitude") is None:
            continue
        if station.get("reference_price") is None:
            continue
        offset, lateral = project_station(route_segments, route_scale, station)
        if offset is None or lateral > max_detour_miles:
            continue
        candidate = dict(station)
        candidate["_offset"] = offset
        candidate["_lateral"] = lateral
        candidate["_price"] = float(station["reference_price"])
        candidates.append(candidate)

    candidates.sort(key=lambda item: (item["_offset"], item["_price"]))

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
            "initial_fuel_used_gallons": round(trip_gallons, 3),
            "estimated_initial_fuel_cost": initial_cost,
            "initial_fuel_reference_price_per_gallon": round(initial_price, 4) if initial_price is not None else None,
            "initial_fuel_price_basis": (
                "Nearest route-corridor station reference price used as a proxy for fuel already in the tank."
                if origin_proxy else "Unavailable: no priced, geocoded station in the route corridor."
            ),
            "estimated_total_trip_fuel_cost": initial_cost,
            "candidate_station_count": len(candidates),
        }
    if not candidates:
        raise NoFeasibleRoute("No geocoded fuel stations were found within the route detour limit.")

    count = len(candidates)
    best_cost = [inf] * count
    best_path = [None] * count
    final_cost = inf
    final_path = None

    # Enumerate the first refuelling stop. Initial fuel is already in the tank.
    for first_index, first in enumerate(candidates):
        distance_to_first = first["_offset"] + first["_lateral"]
        if distance_to_first > initial_range:
            continue
        remaining_initial_range = initial_range - distance_to_first

        distance_to_destination = (
            route_distance_miles - first["_offset"] + first["_lateral"]
        )
        if remaining_initial_range < distance_to_destination <= max_range_miles:
            gallons = (distance_to_destination - remaining_initial_range) / mpg
            cost = gallons * first["_price"]
            if cost < final_cost:
                final_cost = cost
                final_path = [{
                    "station": first,
                    "gallons": gallons,
                    "leg_miles": distance_to_destination,
                }]

        for next_index in range(first_index + 1, count):
            next_station = candidates[next_index]
            leg = (
                next_station["_offset"] - first["_offset"]
                + first["_lateral"] + next_station["_lateral"]
            )
            if leg > max_range_miles:
                continue
            # If the initial tank can reach the next station, the first stop is redundant.
            if leg <= remaining_initial_range:
                continue
            gallons = (leg - remaining_initial_range) / mpg
            cost = gallons * first["_price"]
            if cost < best_cost[next_index]:
                best_cost[next_index] = cost
                best_path[next_index] = [{
                    "station": first, "gallons": gallons, "leg_miles": leg
                }]

    # Once a station is reached after a paid leg, the tank is empty.
    for current_index, current in enumerate(candidates):
        if best_path[current_index] is None:
            continue
        distance_to_destination = (
            route_distance_miles - current["_offset"] + current["_lateral"]
        )
        if distance_to_destination <= max_range_miles:
            gallons = distance_to_destination / mpg
            cost = best_cost[current_index] + gallons * current["_price"]
            if cost < final_cost:
                final_cost = cost
                final_path = best_path[current_index] + [{
                    "station": current, "gallons": gallons,
                    "leg_miles": distance_to_destination,
                }]

        for next_index in range(current_index + 1, count):
            next_station = candidates[next_index]
            leg = (
                next_station["_offset"] - current["_offset"]
                + current["_lateral"] + next_station["_lateral"]
            )
            if leg > max_range_miles:
                continue
            gallons = leg / mpg
            cost = best_cost[current_index] + gallons * current["_price"]
            if cost < best_cost[next_index]:
                best_cost[next_index] = cost
                best_path[next_index] = best_path[current_index] + [{
                    "station": current, "gallons": gallons, "leg_miles": leg
                }]

    if final_path is None:
        raise NoFeasibleRoute(
            "No sequence of available stations can complete the route within the vehicle range. "
            "Increase the detour limit or provide more station coordinates."
        )

    stops = []
    for edge in final_path:
        station = edge["station"]
        gallons = edge["gallons"]
        stops.append({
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
            "gallons_to_purchase": round(float(gallons), 3),
            "estimated_purchase_cost": round(float(gallons) * float(station["_price"]), 2),
            "next_leg_miles": round(float(edge["leg_miles"]), 2),
        })

    total_purchase_gallons = sum(stop["gallons_to_purchase"] for stop in stops)
    total_cost = sum(stop["estimated_purchase_cost"] for stop in stops)
    first = final_path[0]["station"]
    initial_distance = first["_offset"] + first["_lateral"]
    total_distance = initial_distance + sum(edge["leg_miles"] for edge in final_path)
    initial_gallons = initial_distance / mpg
    initial_price = float(first["_price"])
    initial_cost = round(initial_gallons * initial_price, 2)

    return {
        "stops": stops,
        "total_estimated_purchase_cost": round(total_cost, 2),
        "estimated_gallons_to_purchase": round(total_purchase_gallons, 3),
        "total_trip_fuel_gallons": round(total_distance / mpg, 3),
        "estimated_trip_distance_miles": round(total_distance, 2),
        "initial_fuel_used_gallons": round(initial_gallons, 3),
        "estimated_initial_fuel_cost": initial_cost,
        "initial_fuel_reference_price_per_gallon": round(initial_price, 4),
        "initial_fuel_price_basis": "First selected stop reference price used as a proxy for fuel already in the starting tank.",
        "estimated_total_trip_fuel_cost": round(initial_cost + total_cost, 2),
        "candidate_station_count": count,
    }
