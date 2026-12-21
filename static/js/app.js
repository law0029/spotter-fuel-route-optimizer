const map = L.map("map", { scrollWheelZoom: true }).setView([39.5, -98.35], 4);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  referrerPolicy: "strict-origin-when-cross-origin",
  attribution: "&copy; OpenStreetMap contributors"
}).addTo(map);

let routeLayer = null;
const markerLayer = L.layerGroup().addTo(map);
const form = document.getElementById("route-form");
const button = document.getElementById("submit-button");
const errorBox = document.getElementById("error-box");
const loadingBox = document.getElementById("loading-box");
const results = document.getElementById("results");

function money(value) {
  if (value === null || value === undefined) return "Unavailable";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);
}
function clearMap() {
  if (routeLayer) map.removeLayer(routeLayer);
  markerLayer.clearLayers();
}
function addMarker(lat, lon, title, color) {
  markerLayer.addLayer(L.circleMarker([lat, lon], {
    radius: 8, color, weight: 2, fillColor: color, fillOpacity: .95
  }).bindPopup(title));
}
function showStops(stops) {
  const container = document.getElementById("stops-list");
  container.replaceChildren();
  document.getElementById("stop-count").textContent = stops.length + " STOP" + (stops.length === 1 ? "" : "S");
  if (!stops.length) {
    const note = document.createElement("p");
    note.className = "data-note";
    note.textContent = "No refuelling stop is required with the selected starting fuel level and vehicle range.";
    container.append(note);
    return;
  }
  stops.forEach((stop, index) => {
    const card = document.createElement("article");
    card.className = "stop-card";
    const number = document.createElement("div");
    number.className = "stop-number";
    number.textContent = String(index + 1).padStart(2, "0");
    const details = document.createElement("div");
    const name = document.createElement("h4");
    name.textContent = stop.name;
    const location = document.createElement("p");
    const precision = stop.coordinate_precision === "exact" ? "station-level location" : "approximate location";
    location.textContent = stop.city + ", " + stop.state + " \u2192 " + stop.next_leg_miles + " mi next leg \u00b7 " + precision;
    const fuelDetails = document.createElement("p");
    fuelDetails.className = "stop-fuel-details";
    fuelDetails.textContent = stop.fuel_on_arrival_gallons.toFixed(2) + " gal on arrival \u00b7 "
      + stop.gallons_to_purchase.toFixed(2) + " gal purchased \u00b7 "
      + stop.fuel_after_refuelling_gallons.toFixed(2) + " gal after refuelling ("
      + stop.range_after_refuelling_miles.toFixed(0) + " mi range)";
    details.append(name, location, fuelDetails);
    const price = document.createElement("div");
    price.className = "stop-price";
    const cost = document.createElement("strong");
    cost.textContent = money(stop.estimated_purchase_cost);
    const gallons = document.createElement("small");
    gallons.textContent = stop.gallons_to_purchase + " gal \u00d7 " + money(stop.reference_price_per_gallon) + "/gal";
    price.append(cost, gallons);
    card.append(number, details, price);
    container.append(card);
  });
}
function renderRouteOnly(data) {
  clearMap();
  const routeCoordinates = data.route.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
  routeLayer = L.polyline(routeCoordinates, { color: "#58bd8d", weight: 5, opacity: .9 }).addTo(map);
  const first = routeCoordinates[0];
  const last = routeCoordinates[routeCoordinates.length - 1];
  addMarker(first[0], first[1], "Origin", "#6fb7ff");
  addMarker(last[0], last[1], "Destination", "#58bd8d");
  map.fitBounds(routeLayer.getBounds(), { padding: [28, 28] });
  document.getElementById("map-status").textContent = "ROUTE FOUND - STOPS UNAVAILABLE";
}
function renderResult(data) {
  clearMap();
  const routeCoordinates = data.route.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
  routeLayer = L.polyline(routeCoordinates, { color: "#58bd8d", weight: 5, opacity: .9 }).addTo(map);
  addMarker(data.origin.latitude, data.origin.longitude, "Origin", "#6fb7ff");
  addMarker(data.destination.latitude, data.destination.longitude, "Destination", "#58bd8d");
  data.optimization.stops.forEach((stop, index) => {
    const popup = document.createElement("div");
    popup.textContent = (index + 1) + ". " + stop.name + " \u2014 " + stop.city + ", " + stop.state
      + " \u00b7 " + money(stop.reference_price_per_gallon) + "/gal";
    markerLayer.addLayer(L.circleMarker([stop.latitude, stop.longitude], {
      radius: 8, color: "#f2c879", weight: 2, fillColor: "#f2c879", fillOpacity: .95
    }).bindPopup(popup));
  });
  map.fitBounds(routeLayer.getBounds(), { padding: [28, 28] });
  document.getElementById("metric-distance").textContent = data.route.distance_miles.toLocaleString("en-US") + " mi";
  const hours = Math.floor(data.route.duration_minutes / 60);
  const minutes = Math.round(data.route.duration_minutes % 60);
  document.getElementById("metric-duration").textContent = hours + "h " + minutes + "m";
  document.getElementById("metric-gallons").textContent = data.optimization.estimated_gallons_to_purchase;
  document.getElementById("metric-cost").textContent = money(data.optimization.estimated_total_trip_fuel_cost);
  document.getElementById("map-status").textContent = "ROUTE READY";
  showStops(data.optimization.stops);
  results.hidden = false;
  results.scrollIntoView({ behavior: "smooth", block: "start" });
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.hidden = true;
  loadingBox.hidden = false;
  button.disabled = true;
  document.getElementById("map-status").textContent = "CALCULATING";
  const payload = {
    start: document.getElementById("start").value.trim(),
    destination: document.getElementById("destination").value.trim(),
  };
  try {
    const response = await fetch("/api/routes/optimize/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await response.json();
    if (!response.ok) {
      if (data.route && data.route.geometry) renderRouteOnly(data);
      throw new Error(data.error || "The route could not be calculated.");
    }
    renderResult(data);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
    document.getElementById("map-status").textContent = "ROUTE UNAVAILABLE";
  } finally {
    loadingBox.hidden = true;
    button.disabled = false;
  }
});
