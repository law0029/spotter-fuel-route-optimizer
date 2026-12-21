# Architecture and data pipeline

## Components

```mermaid
flowchart TD
    UI[Leaflet web interface] --> API[Django REST API]
    API --> GEO[Geocoding adapter]
    API --> ROUTE[OSRM routing adapter]
    API --> DB[(SQLite / PostgreSQL)]
    API --> OPT[Route-aware optimiser]
    OPT --> DB
    CSV[Assessment fuel-price CSV] --> INGEST[Fuel-price importer]
    INGEST --> DB
    GN[GeoNames US dump] --> CITY[City-centroid enrichment]
    CITY --> DB
    COORD[Verified station-coordinate CSV] --> EXACT[Exact coordinate importer]
    EXACT --> DB
```

## Request lifecycle

1. The client submits origin, destination and vehicle constraints.
2. The API validates the request with Django REST Framework.
3. Origin and destination are geocoded through the provider adapter. Successful results are persisted in `GeocodeCache`.
4. OSRM returns the driving route, duration and GeoJSON geometry. Route responses are cached for six hours.
5. The API queries fuel stations in the route bounding box.
6. The optimiser projects candidate station coordinates onto the route, filters by maximum cross-track detour, and finds a least-cost feasible refuelling sequence.
7. The response includes the route geometry, vehicle assumptions, stop sequence, estimated purchases and data-quality labels.

## Data model

- `FuelStation`: one physical station per OPIS Truckstop ID, including optional coordinates and coordinate precision.
- `FuelPriceObservation`: distinct station/rack/price observations, including the number of source rows represented.
- `GeocodeCache`: persistent cache of origin/destination geocoding lookups.

The supplied source has no timestamp. The importer retains distinct rack/price observations and computes the station reference price as the median of those observations. It does not claim the result is a current price.

## Coordinate enrichment

The assessment CSV has no latitude/longitude columns.

1. `import_geonames_cities` can attach approximate city-centroid coordinates from the GeoNames US dump.
2. `import_station_coordinates` accepts verified station coordinates and marks them as exact or approximate.
3. Exact coordinates replace approximate centroids. The city-centroid command only fills missing coordinates.

The UI and API expose coordinate precision. A city centroid is not represented as an exact truck-stop location.

## External service controls

- Nominatim requests use an identifying User-Agent, a one-request-per-second process-local throttle, and a persistent database cache.
- OSRM requests use a one-request-per-second process-local throttle and a six-hour route cache.
- Public demo services are best-effort and not production SLAs. For multiple web workers, use a shared Redis-backed lock/cache or a provider with an appropriate service agreement.
- Routing and map attribution are displayed in the interface.

## Performance considerations

- Only stations within a route bounding box are loaded from the database.
- Route projection geometry is sampled to a maximum of 1,500 vertices for candidate matching.
- The optimiser evaluates a forward acyclic graph of feasible station transitions.
- No route request is made per fuel station; station access distance is approximated from cross-track distance to keep external calls low.
