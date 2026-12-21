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

A dynamic-programming shortest-path pass chooses the least-cost feasible sequence. It can skip a cheap station when reaching it would make the next leg infeasible, and it can bypass an expensive station when a later cheaper station is still reachable.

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

The starting tank's fuel was purchased before the trip, so its original transaction price is not present in the supplied data. To provide a complete trip-cost estimate, the optimiser values the initial fuel consumed at the first selected stop's reference price. If no refuelling stop is required, it uses the nearest priced station in the route corridor as a proxy. This proxy price and its basis are returned explicitly. If no priced station is available, the total trip-cost estimate is null rather than a misleading zero. The separately reported refuelling purchase cost remains the sum of actual planned purchases at recommended stops.

The objective is fuel-purchase cost only. The assessment does not specify a monetary value for driver time or stop overhead, so the optimiser does not invent one. A strict fuel-cost optimum can therefore include a small top-up at a nearby station when that improves the total fuel bill. The API reports each purchase quantity so this trade-off is visible.

## Price and coordinate confidence

The source price file has no observation timestamp. Each station's reference price is the median of distinct rack/price observations; it is not a live quote.

GeoNames city centroids are marked `approximate`. Import verified station coordinates to improve route projection and detour estimates. The optimiser does not conceal these limitations.
