# Spotter Fuel Route Optimizer

A Django REST API and web interface for planning long-distance US driving routes and selecting cost-aware fuel stops under a vehicle range constraint.

## Assessment requirements

- Accept a US start location and destination.
- Calculate a driving route and render it on an interactive map.
- Recommend fuel stops along the route using the supplied fuel-price dataset.
- Support multiple refuelling stops when a vehicle has a maximum range of 500 miles.
- Use a fuel efficiency of 10 miles per gallon.
- Keep external API calls low through caching and precomputed station data.

## Engineering approach

- **Django 6.1.4 + Django REST Framework** for the API.
- **OSRM** for driving-route geometry and distance.
- **OpenStreetMap/Nominatim** behind a replaceable geocoding adapter, with request throttling and persistent caching.
- **Leaflet** for the map.
- A route-aware, cheaper-station look-ahead refuelling strategy that carries remaining fuel between stops, with NumPy-vectorised station projection.
- CSV ingestion preserves source observations and records data-quality metrics.

## Important dataset limitations

The supplied CSV has 8,151 rows and 7 fields:

- OPIS Truckstop ID
- Truckstop Name
- Address
- City
- State
- Rack ID
- Retail Price

It contains 6,738 distinct station IDs, 57 distinct state/province codes, 26 exact duplicate rows, and no missing values. It does **not** contain station coordinates or price timestamps. Therefore:

1. Price observations must not be described as live/current prices. The application will expose a derived reference price and its observation count.
2. Station coordinates must be enriched before a station can be used for route-distance calculations. The application must distinguish exact station coordinates from city-level approximations and must never invent coordinates.
3. The raw observation history must be retained so that derived prices are auditable.

## Local setup

Requires Python 3.12+ and Git.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py runserver
```

## Data import

Place the assessment CSV at `data/raw/fuel-prices-for-be-assessment.csv`, then run:

```powershell
python manage.py import_fuel_prices data/raw/fuel-prices-for-be-assessment.csv
```

Coordinate enrichment is a separate, explicit step. Supply a CSV with `OPIS Truckstop ID,Latitude,Longitude` and optionally `Coordinate Source,Coordinate Precision`, then run:

```powershell
python manage.py import_station_coordinates data/processed/station-coordinates.csv --default-precision exact --source "verified-geocoder"
```

Use `Coordinate Precision=approximate` for city-centroid matches. The API reports the precision of every recommended stop.

For a zero-key city-level fallback, download the GeoNames US dump and import its populated-place coordinates:

```powershell
Invoke-WebRequest https://download.geonames.org/export/dump/US.zip -OutFile data/raw/US.zip
Expand-Archive data/raw/US.zip -DestinationPath data/raw/geonames -Force
python manage.py import_geonames_cities data/raw/geonames/US.txt
```

GeoNames matches are **city centroids**, not exact truck-stop locations. They are marked `approximate` in the API and UI. Exact station coordinates should replace them when available. GeoNames data is provided under CC BY 4.0; retain attribution and review its terms: https://www.geonames.org/export/.

For user-entered origin/destination lookup, Nominatim is cached and throttled. Its public service is limited to at most one request per second and discourages bulk geocoding; see https://operations.osmfoundation.org/policies/nominatim/.

## Postman demonstration

Import `postman/spotter-fuel-route-optimizer.postman_collection.json` into Postman. The collection includes:

- Dallas → Atlanta: route geometry, fixed vehicle assumptions, stop plan and cost assertions.
- Dallas → New York: multiple-stop feasibility and 500-mile leg assertions.

The collection uses `{{baseUrl}}`, defaulting to `http://127.0.0.1:8000`. Start Django locally before running the requests. A timed walkthrough is provided in [the five-minute Loom script](docs/loom-demo-script.md).

## API

- `GET /api/health/`
- `GET /api/stations/stats/`
- `POST /api/routes/optimize/`

## Vehicle defaults

- Maximum range: 500 miles
- Fuel efficiency: 10 MPG
- Tank capacity implied by those defaults: 50 US gallons
- Initial fuel assumption: full tank at trip start

## External services and attribution

Routes are supplied by OSRM and map tiles by OpenStreetMap contributors. Public demo services are best-effort and have usage restrictions; configure alternative providers through environment settings before production use.

## Verification

The local Windows/Python 3.12 environment has passed:

- `python manage.py check`
- `python manage.py makemigrations --check --dry-run`
- `python manage.py test` — 13 tests passed
- Local HTTP smoke checks for the home page, CSS, JavaScript, health endpoint and station statistics

The supplied CSV imported 6,738 stations and 8,023 distinct rack/price observations from 8,151 source rows. The importer identified 26 exact duplicate rows and retained their source counts.

GeoNames city-centroid enrichment added approximate coordinates to 6,573 of the 6,626 US stations across 3,773 matched city/state pairs (about 99.2% US station coverage). 53 US stations did not match the city index. The other 112 of the 165 stations without coordinates are Canadian stations; the assessment route workflow is US-focused. All 6,573 enriched coordinates are explicitly labelled approximate.

### Local route smoke test

A live local API request for Dallas, TX → Atlanta, GA returned a 784.06-mile OSRM route and two feasible refuelling stops: One9 #1248 in Wilmer, Texas and MR FUEL #1203 in Meridian, Mississippi. The plan purchases 30.150 gallons for an estimated $84.68 in en-route refuelling. Including the 50-gallon starting tank valued at the first selected station's reference price, the estimated total trip fuel cost is $222.46.

A second local smoke test for Dallas, TX → New York, NY returned a 1,550.82-mile route and five feasible refuelling stops. The plan purchases 111.148 gallons for $321.63; the estimated total trip fuel cost, including the starting tank proxy, is $459.41. Cached requests completed in about 0.34–0.43 seconds on the local development machine after vectorised station projection; timings are environment-dependent.

These are verification examples, not promises of current pump pricing. The source file has no price timestamps and the station positions used in these runs are city-centroid approximations. The API distinguishes total trip fuel cost (including an explicitly priced proxy for the full starting tank) from the cost of purchases at recommended stops.
