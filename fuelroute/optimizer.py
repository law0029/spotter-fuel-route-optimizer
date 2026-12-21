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
    stop_penalty_dollars=5.0,
    minimum_purchase_gallons=2.0,
):
    """Minimise refuelling cost with a fuel-state dynamic-programming search.

    The state is (candidate station, remaining range in whole miles). At each
    stop the planner can buy enough fuel to leave with any feasible range up to
    the tank limit. This preserves fuel carried between stops, rather than
    assuming the tank is empty whenever the vehicle reaches another station.
    """
    if max_range_miles <= 0 or mpg <= 0:
        raise ValueError("Range and MPG must be positive.")
    if not 0 < initial_fuel_fraction <= 1:
        raise ValueError("initial_fuel_fraction must be greater than 0 and at most 1.")
    if max_detour_miles < 0 or stop_penalty_dollars < 0 or minimum_purchase_gallons < 0:
        raise ValueError("Detour, stop penalty, and minimum purchase must be non-negative.")

    route_segments, route_scale = _route_measurements(route_coordinates, route_distance_miles)
    max_units = int(max_range_miles)
    initial_units = min(max_units, int(max_range_miles * initial_fuel_fraction))
    min_purchase_units = int(ceil(minimum_purchase_gallons * mpg))

    # Keep the cheapest record at each identical coordinate. With city-centroid
    # enrichment, hundreds of stations may share one city point; retaining the
    # cheapest one is sufficient for route-level planning at that precision.
    by_coordinate = {}
    for station, offset, lateral in project_stations(route_segments, route_scale, stations):
        price = float(station["reference_price"])
        if lateral > max_detour_miles or price <= 0:
            continue
        key = (round(float(station["latitude"]), 5), round(float(station["longitude"]), 5))
        candidate = dict(station)
        candidate.update(_offset=offset, _lateral=lateral, _price=price)
        existing = by_coordinate.get(key)
        if existing is None or price < existing["_price"]:
            by_coordinate[key] = candidate
    candidates = sorted(by_coordinate.values(), key=lambda item: (item["_offset"], item["_lateral"], item["_price"]))

    def no_stop_result(initial_price=None):
        trip_gallons = route_distance_miles / mpg
        initial_cost = round(trip_gallons * initial_price, 2) if initial_price is not None else None
        return {
            "stops": [], "total_estimated_purchase_cost": 0.0,
            "estimated_gallons_to_purchase": 0.0,
            "total_trip_fuel_gallons": round(trip_gallons, 3),
            "estimated_trip_distance_miles": round(route_distance_miles, 2),
            "starting_tank_gallons": round(max_range_miles / mpg * initial_fuel_fraction, 3),
            "initial_fuel_consumed_before_first_stop_gallons": round(trip_gallons, 3),
            "estimated_initial_fuel_cost": initial_cost,
            "initial_fuel_reference_price_per_gallon": round(initial_price, 4) if initial_price is not None else None,
            "initial_fuel_price_basis": "Nearest route-corridor station price used as a proxy for fuel already in the starting tank." if initial_price is not None else "Unavailable: no priced, geocoded station in the route corridor.",
            "estimated_total_trip_fuel_cost": initial_cost,
            "stop_penalty_dollars": stop_penalty_dollars,
            "optimization_objective_cost": 0.0,
            "candidate_station_count": len(candidates),
        }

    if route_distance_miles <= max_range_miles * initial_fuel_fraction:
        proxy = min(candidates, key=lambda item: item["_offset"] + item["_lateral"], default=None)
        return no_stop_result(proxy["_price"] if proxy else None)
    if not candidates:
        raise NoFeasibleRoute("No priced, geocoded fuel stations were found near this route.")

    def solve(allow_small_final=False):
        count = len(candidates)
        states = max_units + 1
        costs = np.full((count, states), inf, dtype=np.float64)
        parent_station = np.full((count, states), -1, dtype=np.int32)
        parent_departure = np.full((count, states), -1, dtype=np.int16)
        parent_arrival = np.full((count, states), -1, dtype=np.int16)

        # The initial tank is already full. Each candidate reachable from the
        # origin is a possible first stop; ceil() makes range checks conservative.
        for i, station in enumerate(candidates):
            distance = station["_offset"] + station["_lateral"]
            consumed_units = int(ceil(distance - 1e-9))
            remaining = initial_units - consumed_units
            if 0 <= remaining <= max_units:
                costs[i, remaining] = 0.0

        best_final = None
        minimum_final_units = 1 if allow_small_final else min_purchase_units

        for i, station in enumerate(candidates):
            arrival_costs = costs[i]
            if not np.isfinite(arrival_costs).any():
                continue
            price_per_mile = station["_price"] / mpg

            # For every departure range, find the cheapest arrival-fuel state
            # that can be topped up by at least the minimum purchase quantity.
            leave_costs = np.full(states, inf, dtype=np.float64)
            leave_arrival = np.full(states, -1, dtype=np.int16)
            prefix_value = inf
            prefix_fuel = -1
            for departure in range(states):
                eligible_arrival = departure - min_purchase_units
                if eligible_arrival >= 0 and arrival_costs[eligible_arrival] < inf:
                    adjusted = arrival_costs[eligible_arrival] - eligible_arrival * price_per_mile
                    if adjusted < prefix_value:
                        prefix_value = adjusted
                        prefix_fuel = eligible_arrival
                if prefix_fuel >= 0:
                    leave_costs[departure] = (
                        prefix_value + departure * price_per_mile + stop_penalty_dollars
                    )
                    leave_arrival[departure] = prefix_fuel

            # A final stop may buy less than 2 gallons only in the fallback pass,
            # and only when that small amount is needed to reach the destination.
            destination_leg = route_distance_miles - station["_offset"] + station["_lateral"]
            destination_units = int(ceil(destination_leg - 1e-9))
            if 1 <= destination_units <= max_units:
                for arrival_fuel in np.flatnonzero(np.isfinite(arrival_costs)):
                    purchase_units = max(0, destination_units - int(arrival_fuel))
                    if purchase_units < minimum_final_units:
                        continue
                    total = (
                        arrival_costs[arrival_fuel]
                        + purchase_units * price_per_mile
                        + stop_penalty_dollars
                    )
                    if best_final is None or total < best_final[0]:
                        best_final = (total, i, int(arrival_fuel), int(arrival_fuel) + purchase_units)

            # Move from this selected stop to every later station that can be
            # reached. Remaining fuel is carried into the next station's state.
            for j in range(i + 1, count):
                following = candidates[j]
                along = following["_offset"] - station["_offset"]
                if along > max_range_miles:
                    break
                leg = along + station["_lateral"] + following["_lateral"]
                consumption_units = int(ceil(leg - 1e-9))
                if consumption_units < 1 or consumption_units > max_units:
                    continue
                candidate_costs = leave_costs[consumption_units:]
                target_costs = costs[j, :states - consumption_units]
                better = candidate_costs < target_costs
                if not better.any():
                    continue
                target_costs[better] = candidate_costs[better]
                departure_states = np.arange(consumption_units, states, dtype=np.int16)
                parent_station[j, :states - consumption_units][better] = i
                parent_departure[j, :states - consumption_units][better] = departure_states[better]
                parent_arrival[j, :states - consumption_units][better] = leave_arrival[consumption_units:][better]

        if best_final is None:
            return None
        # Reconstruct selected refuelling stops from the final state to the origin.
        _, current_station, current_arrival, current_departure = best_final
        reverse_path = []
        while current_station >= 0:
            reverse_path.append((current_station, current_arrival, current_departure))
            previous_station = int(parent_station[current_station, current_arrival])
            if previous_station < 0:
                break
            previous_departure = int(parent_departure[current_station, current_arrival])
            previous_arrival = int(parent_arrival[current_station, current_arrival])
            current_station, current_arrival, current_departure = (
                previous_station, previous_arrival, previous_departure
            )
        reverse_path.reverse()
        return best_final[0], reverse_path

    solution = solve(allow_small_final=False)
    small_final_top_up = False
    if solution is None:
        solution = solve(allow_small_final=True)
        small_final_top_up = solution is not None
    if solution is None:
        raise NoFeasibleRoute(
            "No feasible sequence of available fuel stations can reach the destination "
            "within the vehicle's range. More complete station coverage is required."
        )

    objective_cost, path = solution
    output_stops = []
    purchase_total = 0.0
    gallons_total = 0.0
    for position, (station_index, arrival_units, departure_units) in enumerate(path):
        station = candidates[station_index]
        if position + 1 < len(path):
            next_station = candidates[path[position + 1][0]]
            next_leg = (
                next_station["_offset"] - station["_offset"]
                + station["_lateral"] + next_station["_lateral"]
            )
        else:
            next_leg = route_distance_miles - station["_offset"] + station["_lateral"]
        purchase_units = departure_units - arrival_units
        gallons = purchase_units / mpg
        purchase_cost = gallons * station["_price"]
        purchase_total += purchase_cost
        gallons_total += gallons
        output_stops.append({
            "opis_id": str(station["opis_id"]), "name": station["name"],
            "address": station.get("address", ""), "city": station["city"],
            "state": station["state"], "latitude": float(station["latitude"]),
            "longitude": float(station["longitude"]),
            "reference_price_per_gallon": round(station["_price"], 4),
            "coordinate_precision": station.get("coordinate_precision", "unknown"),
            "distance_from_route_miles": round(float(station["_lateral"]), 2),
            "distance_from_start_miles": round(float(station["_offset"]), 2),
            "fuel_on_arrival_gallons": round(arrival_units / mpg, 2),
            "fuel_after_refuelling_gallons": round(departure_units / mpg, 2),
            "range_on_arrival_miles": float(arrival_units),
            "range_after_refuelling_miles": float(departure_units),
            "gallons_to_purchase": round(gallons, 2),
            "estimated_purchase_cost": round(purchase_cost, 2),
            "next_leg_miles": round(float(next_leg), 2),
        })

    first_station = candidates[path[0][0]]
    first_distance = first_station["_offset"] + first_station["_lateral"]
    initial_gallons = max_range_miles / mpg * initial_fuel_fraction
    initial_cost = initial_gallons * first_station["_price"]
    return {
        "stops": output_stops,
        "total_estimated_purchase_cost": round(purchase_total, 2),
        "estimated_gallons_to_purchase": round(gallons_total, 2),
        "total_trip_fuel_gallons": round(route_distance_miles / mpg, 2),
        "estimated_trip_distance_miles": round(route_distance_miles, 2),
        "starting_tank_gallons": round(initial_gallons, 2),
        "initial_fuel_consumed_before_first_stop_gallons": round(first_distance / mpg, 2),
        "estimated_initial_fuel_cost": round(initial_cost, 2),
        "initial_fuel_reference_price_per_gallon": round(first_station["_price"], 4),
        "initial_fuel_price_basis": "First selected stop's reference price used as a proxy for the full starting tank's cost.",
        "estimated_total_trip_fuel_cost": round(initial_cost + purchase_total, 2),
        "stop_penalty_dollars": stop_penalty_dollars,
        "optimization_objective_cost": round(objective_cost, 2),
        "minimum_purchase_gallons": minimum_purchase_gallons,
        "small_final_top_up_required": small_final_top_up,
        "candidate_station_count": len(candidates),
    }
