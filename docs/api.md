# API reference

## `POST /api/routes/optimize/`

Request JSON:

```json
{
  "start": "Dallas, TX",
  "destination": "Atlanta, GA"
}
```

Both locations must be represented in the local US city/station coordinate index and use `City, ST` format. Unknown or malformed locations return HTTP 400. OSRM routing failures return HTTP 503.

Successful responses include:

- `map_url`: Google Maps directions URL with the selected fuel stops as waypoints.
- `origin` and `destination`: resolved local city-centroid coordinates and coordinate precision.
- `route`: OSRM distance, duration, and GeoJSON geometry.
- `vehicle`: 500-mile range, 10 MPG, 50-gallon implied tank, and full-tank starting assumption.
- `optimization.stops`: station, reference price, gallons on arrival, gallons purchased, fuel after refuelling, next-leg distance, and estimated purchase cost.
- `optimization.total_estimated_purchase_cost`: estimated money spent at the recommended stops.
- `optimization.estimated_total_trip_fuel_cost`: includes an explicitly labelled proxy estimate for the starting tank.
- `optimization.stop_penalty_dollars` and `optimization.optimization_objective_cost`: expose the $5-per-stop optimisation penalty.
- `data_quality`: price basis, approximate-coordinate count, and number of candidate stations evaluated.
- `performance_ms`: geocoding/local lookup, routing, station query, optimisation, and total timings.

## Other endpoints

- `GET /api/health/`: service health.
- `GET /api/stations/stats/`: imported station and coordinate coverage.
