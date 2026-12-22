# Spotter Fuel Route Optimizer

A Django REST API and web interface that plans US driving routes and recommends cost-aware fuel stops while respecting a vehicle's 500-mile maximum range.

## Assessment requirements

- Accept a US starting location and destination.
- Calculate a driving route and display it on a map.
- Find fuel stations along the route and consider their supplied fuel prices.
- Plan multiple refuelling stops for a vehicle with a 500-mile maximum range.
- Use the specified fuel efficiency of 10 miles per gallon.
- Keep external service calls low and return results quickly.

## Implementation

- **Django 6.1.4 + Django REST Framework** provide the API.
- **Local station/city index** resolves city-and-state inputs without an external geocoding request.
- **OSRM** is the only per-trip external service call; it calculates the road route and GeoJSON geometry. Route results are cached for six hours using only origin/destination coordinates.
- **Leaflet** draws the route and stop markers in the web interface. The API also returns a Google Maps directions `map_url` containing the selected stops as waypoints.
- **NumPy route projection** finds stations near the route corridor.
- **Fuel-state dynamic programming** searches feasible refuelling paths, carries remaining fuel between stops, minimises estimated purchase cost plus a $5 penalty per stop, and normally requires at least 2 gallons at an intermediate stop.

## Data and reproducible setup

The supplied assessment CSV contains station IDs, names, city/state, rack IDs, and retail-price observations. It does not contain coordinates or price timestamps. The supplied assessment CSV is included at `data/raw/fuel-prices-for-be-assessment.csv`, so a fresh clone can be prepared without manually sourcing the dataset.

The repository includes `data/processed/station-coordinates-geonames.csv`, a compact coordinate seed matched to the station IDs using GeoNames populated-place coordinates. These are **approximate city-centroid coordinates**, not exact forecourt positions. GeoNames attribution and licence details are in `data/processed/GEONAMES_ATTRIBUTION.md`.

Fresh clone setup (Windows PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py import_fuel_prices data/raw/fuel-prices-for-be-assessment.csv
python manage.py import_station_coordinates data/processed/station-coordinates-geonames.csv --default-precision approximate --source "GeoNames city centroid"
python manage.py import_geonames_city_index data/processed/us-cities-geonames.csv
python manage.py runserver
```

The local city index is preloaded from the committed GeoNames US populated-place dataset (178,235 city/state entries), so origins and destinations do not need external geocoding calls. The station-coordinate seed separately enriches the fuel stations for route-corridor matching. If a city/state pair is not represented in the local dataset, the API returns HTTP 400 with a clear input/data-coverage message instead of reporting an external-service outage. The application does not bulk-geocode stations.

## Optimisation model

A full tank implies 50 gallons (500 miles divided by 10 MPG). The optimiser projects priced stations onto the OSRM route, removes stations more than 15 miles from the route corridor, and uses a dynamic-programming search over station and remaining-fuel states. It can buy extra fuel at a cheaper station and carry that fuel through a more expensive station. A $5 stop penalty discourages unnecessary stops; the normal pass avoids intermediate purchases below 2 gallons. A smaller final top-up is allowed only if it is necessary to reach the destination.

The station-to-station distance is an estimate based on along-route distance plus each station's cross-track distance. It is not a turn-by-turn road detour. The fuel price is the median of the source's distinct rack/price observations; because the source has no timestamps, it is a reference value, not a live pump quote.

The API separates estimated purchases at recommended stops from the estimated cost of the starting tank. The starting tank's original purchase price is unknown, so the response uses the first selected stop's reference price as a clearly labelled proxy.

## API

- `GET /api/health/`
- `GET /api/stations/stats/`
- `POST /api/routes/optimize/`

Example request:

```json
{
  "start": "Dallas, TX",
  "destination": "Atlanta, GA"
}
```

The route response includes route distance/duration/geometry, vehicle assumptions, recommended stops, fuel-on-arrival and fuel-after-refuelling values, estimated purchase costs, data-quality notes, performance timings, and `map_url`. Invalid or unrecognised local city inputs return HTTP 400. A routing provider outage returns HTTP 503.

## Postman demonstration

Import `postman/spotter-fuel-route-optimizer.postman_collection.json` into Postman. It includes Dallas-to-Atlanta and Dallas-to-New-York requests with route, stop, and range assertions. The collection uses `{{baseUrl}}`, defaulting to `http://127.0.0.1:8000`.

## Verification

Latest local verification (22 December 2026):

- `python manage.py check`: passed with no issues.
- `node --check static/js/app.js`: passed.
- `python manage.py test --verbosity 2`: 18 tests passed.
- End-to-end API checks against OSRM succeeded for seven routes across different US regions.
- Dallas, TX to Atlanta, GA: 785.49 miles, 1 recommended stop, $81.00 estimated en-route purchases.
- Dallas, TX to New York, NY: 1,554.09 miles, 3 recommended stops, $308.53 estimated en-route purchases.
- Short-route checks (Los Angeles–Las Vegas, Chicago–Detroit, New York–Boston, Miami–Orlando, and Seattle–Portland) correctly returned no refuelling stops when the initial full tank covered the trip.

These figures are local verification results, not live-price guarantees. OSRM route geometry, station-centroid approximations, and the supplied reference prices all affect the estimates; the source fuel prices are not live pump quotes.

## External services and attribution

- Driving route: OSRM.
- Route/map data attribution: OpenStreetMap contributors.
- Approximate city coordinates: GeoNames, CC BY 4.0; see `data/processed/GEONAMES_ATTRIBUTION.md`.

Public routing services are best-effort and may impose their own fair-use limits. Route responses are cached to reduce repeated calls.
