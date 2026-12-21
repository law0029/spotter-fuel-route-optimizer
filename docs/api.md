# API contract

Base URL: `http://127.0.0.1:8000`

## Health

`GET /api/health/`

Returns service status.

## Station data coverage

`GET /api/stations/stats/`

Returns imported station count, geocoded count, coordinate precision counts, observation count and the source-price caveat.

## Optimise a route

`POST /api/routes/optimize/`

Example request:

```json
{
  "start": "Dallas, TX",
  "destination": "Atlanta, GA"
}
```

The vehicle assumptions are fixed to the assessment values: 500-mile maximum range, 10 MPG and a full starting tank. The optimiser considers stations within a 15-mile cross-track corridor; this is an explicit modelling assumption, not a user-configurable setting.

### Successful response

The response contains:

- `origin` and `destination` geocoding results
- `route.distance_miles`, `route.duration_minutes` and GeoJSON `route.geometry`
- `vehicle` assumptions and derived tank capacity
- `optimization.stops`, purchase quantities and costs
- `optimization.estimated_total_trip_fuel_cost`, including a disclosed reference-price proxy for the starting tank
- `optimization.starting_tank_gallons` and `optimization.initial_fuel_consumed_before_first_stop_gallons`
- `data_quality` labels for approximate coordinates and reference prices
- `performance_ms` timings for geocoding, routing, station lookup, optimisation and total request processing
- routing and map attribution

### Infeasible optimisation

If a route exists but no feasible fuel-stop sequence can be found, the API returns HTTP 422 with the route geometry and a reason. The interface still renders the route and displays the optimisation warning.

### Validation

- `start` and `destination` are required strings.


## Postman collection

Import `postman/spotter-fuel-route-optimizer.postman_collection.json` and set `baseUrl` to the running Django server. The collection exercises a medium route and a long multi-stop route, with automated checks for GeoJSON geometry, the fixed 500-mile / 10-MPG assumptions, stop-leg feasibility and fuel-cost fields.
