# Five-minute assessment demo script

Target duration: 4 minutes 40 seconds. Keep Postman and the relevant source files ready before recording.

## 0:00–0:20 — Introduction

"Hi, I'm Ayanfejesu Akande. This is my Django implementation of the Spotter fuel-route assessment. It accepts US start and destination locations, returns a driving route, and plans cost-aware refuelling stops for a 500-mile-range vehicle at 10 MPG."

## 0:20–1:25 — Medium route in Postman

1. Open the collection request **Dallas to Atlanta - route and cost-aware refuelling**.
2. Show that the request body contains only `start` and `destination`.
3. Send the request.
4. Show the route distance and GeoJSON geometry, the fixed vehicle assumptions, recommended stops, per-stop purchase quantities and costs, and total trip fuel estimate.
5. Explain that the total trip estimate includes the starting tank using a disclosed station-price proxy, while the en-route purchase total is reported separately.

## 1:25–2:10 — Long route and multiple stops

1. Open **Dallas to New York - multiple refuelling stops** and send it.
2. Show that the route requires multiple stops.
3. Point to `next_leg_miles` and `gallons_to_purchase` for each stop.
4. Explain that the planner carries remaining fuel forward: it buys only enough to reach a cheaper station when one is reachable; otherwise it fills the tank and advances to the furthest reachable station.
5. Show the automated Postman assertions for the 500-mile leg limit.

## 2:10–3:25 — Code walkthrough

1. Open `fuelroute/views.py`: request validation, geocoding, one OSRM route request, station lookup and response.
2. Open `fuelroute/services.py`: Nominatim request throttling, persistent geocode cache and cached OSRM route response.
3. Open `fuelroute/optimizer.py`: route projection and cheaper-station look-ahead with remaining fuel carried between stops.
4. Briefly show `fuelroute/management/commands/import_fuel_prices.py`: duplicate handling and retention of distinct price observations.

## 3:25–4:10 — Data quality and assumptions

"The supplied CSV has no coordinates or timestamps. I enriched city/state matches with GeoNames city centroids and label them approximate, rather than claiming they are exact station locations. Prices are derived reference prices, not live quotes. Station access distance is a geometric estimate rather than a turn-by-turn detour."

Show the `data_quality` response fields or the optimisation documentation.

## 4:10–4:40 — Tests and close

1. Show the terminal result for `python manage.py test` with all 13 tests passing.
2. Briefly show the GitHub Actions passing run and repository.
3. Close: "The implementation is documented, tested, and available in the linked GitHub repository. Thank you for reviewing it."

## Recording checklist

- [ ] Use a clean browser window with Postman and VS Code ready.
- [ ] Ensure the local Django server is running.
- [ ] Run the collection once before recording so responses are ready and cached.
- [ ] Keep secrets, personal inboxes and unrelated browser tabs off-screen.
- [ ] Keep the recording under five minutes.
- [ ] Upload the Loom link through the Spotter assessment questionnaire.
