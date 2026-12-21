# Fuel-stop optimisation model

## Vehicle assumptions

- Maximum driving range on a full tank: 500 miles.
- Fuel efficiency: 10 miles per US gallon.
- Implied tank capacity: 50 gallons.
- Starting tank: full.

## Route projection and candidate stations

OSRM supplies route geometry and total driving distance. The optimiser projects each station onto the route and calculates its progress along the route and its cross-track distance. Stations more than 15 miles from the route corridor are excluded. Identical coordinate points are collapsed to the lowest-price record because city-centroid enrichment cannot distinguish stations sharing the same approximate point.

Estimated travel distance between two stations is the along-route distance between their projections plus both stations' cross-track distances. This is a corridor estimate, not a turn-by-turn road detour. Coordinates derived from GeoNames are city-centroid approximations, not exact forecourt positions.

## Fuel-state dynamic programming

The optimiser uses a bounded dynamic-programming state: **candidate station + remaining driving range**. Remaining range is represented in whole miles. Each route leg is rounded up to the next whole mile before a transition is accepted, making the range check conservative.

The initial full tank creates starting states for every candidate station reachable within 500 miles. At each station, the algorithm considers possible departure fuel levels up to the 500-mile tank limit. It can buy additional fuel, carry unused fuel to the next station, and buy less at a more expensive station later. This is important: the algorithm does not assume the tank becomes empty at every stop.

For each purchase, the estimated fuel cost is calculated using the current station's reference price. The optimisation objective adds a fixed **$5 penalty per refuelling stop**, which discourages unnecessary stops. The normal pass requires at least 2 gallons at every stop. If no route is possible under that rule, a fallback pass may allow a smaller final top-up only when it is needed to reach the destination; intermediate stops still require at least 2 gallons.

The dynamic programme compares complete feasible paths and selects the lowest objective cost among the available candidate stations. It respects the 500-mile range at every transition. Its result is optimal within the discretised range model and the supplied candidate/coordinate assumptions, not a guarantee of the globally cheapest real-world journey.

## Cost interpretation

The API reports fuel purchased at each stop separately from the estimated cost of fuel already in the starting tank. The original price paid for the starting tank is not in the source data, so the application values the full starting tank using the first selected stop's reference price as an explicitly labelled proxy. The optimisation objective is purchase cost plus stop penalties; the displayed purchase total excludes the penalties.

The response includes fuel on arrival, gallons purchased, fuel after refuelling, next-leg distance, estimated purchase cost, the stop penalty, and the resulting objective value. This makes the planner's decisions auditable.

## Price and coordinate confidence

The source price file has no observation timestamp. The reference price is the median of distinct rack/price observations and is not a live quote. GeoNames city centroids are marked `approximate`; exact station coordinates should replace them when available.
