# Fuel-stop optimisation model

## Vehicle model

Assessment defaults:

- Maximum range per full tank: 500 miles
- Fuel efficiency: 10 miles per US gallon
- Implied tank capacity: 50 gallons
- Initial tank: full at trip start

## Route projection

The OSRM route supplies GeoJSON coordinates and total driving distance. Route vertices are converted to cumulative miles and scaled to the OSRM distance.

For each geocoded station, the optimiser finds the nearest route segment and calculates:

- `route_offset_miles`: progress along the route
- `cross_track_miles`: lateral distance from the route

Stations more than 15 miles cross-track from the route are excluded. This fixed corridor is an explicit modelling assumption.

The approximate distance from station A to station B is:

`along-route distance + cross-track(A) + cross-track(B)`

This estimates leaving the route to reach A and rejoining it before travelling to B. It is not a turn-by-turn detour route. City-centroid coordinates introduce additional positional uncertainty.

## Feasible refuelling sequence

The optimiser builds a forward graph:

- The start can reach a station only if the initial fuel range covers the approach.
- A station can reach a later station or the destination only if the leg fits within a full tank's range.
- The first refuelling purchase subtracts the remaining initial fuel range.
- Subsequent stops purchase enough fuel for the next selected leg.
- Fuel already in the initial tank is treated as sunk cost and is excluded from the estimated purchase cost.

The planner uses a cheaper-station look-ahead strategy. At each selected station it checks all later stations reachable within a full tank. If a cheaper station is reachable, it buys only enough fuel to reach the cheapest such station. If no cheaper station is reachable, it fills the tank and proceeds to the furthest reachable station (or directly to the destination when possible). The starting tank is treated as already full.

This avoids a common weakness in a station-to-station shortest path that buys exactly enough for every next leg: that simpler model can leave cheap fuel unused and force larger purchases at a more expensive stop. The look-ahead planner carries remaining fuel forward between stops. Its cost objective assumes no monetary penalty for making a stop; therefore small top-ups can still be rational when a cheaper station is close. Station access distances remain geometric estimates, not turn-by-turn detours.

## Cost interpretation

For a refuelling leg:

`purchase gallons = required additional miles / MPG`

`estimated purchase cost = purchase gallons × station reference price`

The response reports:

- recommended stop sequence
- gallons to purchase at each stop
- estimated purchase cost at each stop
- total estimated purchase cost at recommended stops
- total fuel consumed over the route including estimated station access distance
- initial fuel consumed before the first stop
- estimated total trip fuel cost, including fuel consumed from the starting tank

The starting tank's fuel was purchased before the trip, so its original transaction price is not present in the supplied data. For trips that require refuelling, the optimiser values the full starting tank (50 gallons under the assessment assumptions) at the first selected refuelling station's reference price. If no refuelling stop is required, it values only the fuel consumed on the trip at the nearest priced station in the route corridor. This proxy price and its basis are returned explicitly. If no priced station is available, the total trip-cost estimate is null rather than a misleading zero. The separately reported refuelling purchase cost remains the sum of actual planned purchases at recommended stops. Fuel consumed before the first stop is reported separately from the full starting-tank quantity.

The objective is fuel-purchase cost only. The assessment does not specify a monetary value for driver time or stop overhead, so the optimiser does not invent one. A strict fuel-cost optimum can therefore include a small top-up at a nearby station when that improves the total fuel bill. The API reports each purchase quantity so this trade-off is visible.

## Price and coordinate confidence

The source price file has no observation timestamp. Each station's reference price is the median of distinct rack/price observations; it is not a live quote.

GeoNames city centroids are marked `approximate`. Import verified station coordinates to improve route projection and detour estimates. The optimiser does not conceal these limitations.
