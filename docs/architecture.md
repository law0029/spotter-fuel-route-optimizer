# Architecture and data pipeline

## Components

```mermaid
flowchart TD
    UI[Leaflet web interface] --> API[Django REST API]
    API --> CITY[Local city/station coordinate index]
    API --> ROUTE[OSRM routing adapter]
    API --> DB[(SQLite / PostgreSQL)]
    API --> OPT[Fuel-state dynamic-programming optimiser]
    OPT --> DB
    CSV[Assessment fuel-price CSV] --> INGEST[Fuel-price importer]
    INGEST --> DB
    GEO[GeoNames-derived coordinate seed] --> COORD[Station coordinate importer]
    COORD --> DB
```

## Request lifecycle

1. The browser submits a US city/state origin and destination.
2. Django REST Framework validates the request.
3. The backend resolves both places locally from the imported station/city coordinate index. No external geocoder is called.
4. OSRM returns the driving route, duration, and GeoJSON geometry. The six-hour cache key contains only the origin and destination latitude/longitude pairs.
5. The API queries priced stations in the route bounding box.
6. NumPy projects stations onto the route corridor and excludes stations outside the configured cross-track threshold.
7. Dynamic programming searches station and remaining-range states, including fuel carried between stops.
8. The response includes route geometry, a Google Maps directions URL with stop waypoints, vehicle assumptions, stop details, data-quality labels, and performance timings.

## Data model

- `FuelStation`: one physical station per OPIS Truckstop ID, with coordinates, precision, and derived reference price.
- `FuelPriceObservation`: distinct station/rack/price observations and source-row counts.
- `GeocodeCache`: persistent local city lookup cache.

The source price file has no timestamp. The importer retains distinct rack/price observations and computes a median reference price; it does not call it a current price.

## Coordinate enrichment

The supplied fuel-price CSV has no coordinates. A compact GeoNames-derived coordinate seed is committed in `data/processed/station-coordinates-geonames.csv`. The seed maps station IDs to populated-place city centroids and is imported after the fuel-price CSV. These coordinates are labelled approximate. Exact station coordinates can replace them using `import_station_coordinates`. Attribution is in `data/processed/GEONAMES_ATTRIBUTION.md`.

## External service controls

- City/state resolution uses the local station/city index; no Nominatim request is made. Unknown local city entries return HTTP 400.
- OSRM is the only per-trip external service call. Requests are throttled to respect the public demo service and cached for six hours.
- DRF request throttling is not configured, so anonymous assessment reviewers are not blocked by the previous 30-requests/hour application limit.
- Public OSRM availability is best-effort and not a production SLA.

## Fuel-state dynamic programming

The state records the current candidate station and remaining driving range in one-mile units. At a station, the algorithm considers feasible purchases up to the 500-mile tank range, applies the station's fuel price and a $5 stop penalty, then carries remaining fuel into reachable later stations. Intermediate purchases are normally at least 2 gallons; a smaller final purchase is allowed only as a fallback when required to reach the destination.

## Performance considerations

- Only stations in the route bounding box are queried.
- Route geometry is sampled to a maximum of 1,500 vertices for station projection.
- Identical coordinate points are collapsed to the cheapest station record at that point.
- The dynamic-programming state space is bounded by the 500-mile range.
- No external route request is made per station; station access distance is an explicitly approximate corridor estimate.
