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

- **Django + Django REST Framework** for the API.
- **OSRM** for driving-route geometry and distance.
- **OpenStreetMap/Nominatim** behind a replaceable geocoding adapter, with request throttling and persistent caching.
- **Leaflet** for the map.
- A route-aware shortest-path optimisation over feasible refuelling stops, not a nearest-cheapest-station greedy rule.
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

Use `Coordinate Precision=approximate` for city-centroid matches. The API reports the precision of every recommended stop. Do not run bulk geocoding against a public provider without respecting its policy and caching every result.

## API

- `GET /api/health/`
- `GET /api/stations/stats/`
- `POST /api/routes/optimize/`

## Vehicle defaults

- Maximum range: 500 miles
- Fuel efficiency: 10 MPG
- Tank capacity implied by those defaults: 50 US gallons
- Initial fuel assumption: full tank (configurable in the request)

## External services and attribution

Routes are supplied by OSRM and map tiles by OpenStreetMap contributors. Public demo services are best-effort and have usage restrictions; configure alternative providers through environment settings before production use.

## Status

Initial project scaffold. Features and tests will be marked complete only after they have been implemented and verified.
