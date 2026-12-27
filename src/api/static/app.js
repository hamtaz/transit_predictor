"use strict";

const DEBOUNCE_MS = 300;
const HEALTH_TIMEOUT_MS = 2000;
const MIN_LETTERS = 2;
const DAYS_AHEAD = 7;
const FIRST_RESULTS = 7;
const MORE_RESULTS = 5;
const $ = (id) => document.getElementById(id);

const oslo = (options) =>
  new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Oslo", ...options });
const clock = oslo({ hour: "2-digit", minute: "2-digit" });
const shortDay = oslo({ weekday: "short", day: "numeric", month: "short" });
const dayAndClock = oslo({
  day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
});
const longDay = new Intl.DateTimeFormat("en-GB", {
  weekday: "long", day: "numeric", month: "long", timeZone: "UTC",
});

let loading = new AbortController();

/** YYYY-MM-DD in Oslo, whatever time zone the device is in. */
function osloDate(time) {
  const parts = oslo({ year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(time);
  const get = (type) => parts.find((p) => p.type === type).value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function addDays(day, n) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + n);
  return date.toISOString().slice(0, 10);
}

const dayName = (day) => longDay.format(new Date(`${day}T00:00:00Z`));

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setStatus(id, text, isError = false) {
  $(id).textContent = text;
  $(id).classList.toggle("error", isError);
}

async function get(path, params, signal) {
  const response = await fetch(`${path}?${new URLSearchParams(params)}`, { signal });
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  return response.json();
}

// ---- Choosing a stop ----

const hasLetters = (platforms) => platforms.some((p) => p.code);

/** One choice per stop. Stops with lettered platforms also get one per platform. */
function choices({ place_id: id, label, platforms }) {
  if (!hasLetters(platforms)) return [{ id, place: id, label, platforms, detail: "" }];
  const count = platforms.length === 2 ? "both" : `all ${platforms.length}`;
  const whole = { id, place: id, label, platforms, detail: `${count} platforms` };
  if (platforms.length === 1) return [{ ...whole, detail: "" }];
  return [
    whole,
    ...platforms.map((p) => ({
      id: p.quay_id,
      place: id,
      platforms: [p],
      label: p.code ? `${label} ${p.code}` : label,
      detail: "",
    })),
  ];
}

/** A search field with a list of stops under it. */
function stopPicker(id) {
  const input = $(id);
  const list = $(`${id}-stops`);
  const status = `${id}-status`;
  const picker = { input, choice: null };
  let request = new AbortController();
  let timer;

  /** Drop any running search; the returned signal tells when this one is dropped. */
  picker.restart = () => {
    clearTimeout(timer);
    request.abort();
    request = new AbortController();
    list.replaceChildren();
    return request.signal;
  };

  picker.set = (choice, text) => {
    picker.restart();
    picker.choice = choice;
    input.value = text;
    setStatus(status, choice?.detail ?? "");
  };

  picker.offer = (options) => {
    list.replaceChildren(...options.map((choice) => {
      const button = element("button");
      button.type = "button";
      button.append(element("strong", choice.label));
      if (choice.detail) button.append(element("small", choice.detail));
      button.addEventListener("click", () => {
        picker.set(choice, choice.label);
        input.focus();
      });
      const item = element("li");
      item.append(button);
      return item;
    }));
  };

  async function search() {
    const signal = picker.restart();
    const q = input.value.trim();
    if (q.length < MIN_LETTERS) {
      setStatus(status, q ? `Type at least ${MIN_LETTERS} letters.` : "");
      return;
    }
    setStatus(status, "Searching…");
    try {
      const places = await get("places", { q }, signal);
      if (signal.aborted) return;
      setStatus(status, places.length
        ? "Pick a stop from the list."
        : `No stop found for “${q}”. Check the spelling or try a shorter name.`);
      picker.offer(places.flatMap(choices));
    } catch (error) {
      if (signal.aborted) return;
      setStatus(status, "Could not search for stops. Try again in a moment.", true);
    }
  }

  input.addEventListener("input", () => {
    picker.choice = null;
    picker.restart();
    timer = setTimeout(search, DEBOUNCE_MS);
  });
  picker.require = () => {
    if (picker.choice) return true;
    setStatus(status, input.value.trim() ? "Pick a stop from the list." : "Choose a stop.", true);
    return false;
  };
  return picker;
}

function swapStops() {
  const [fromStop, toStop] = [from, to].map((p) => [p.choice, p.input.value]);
  from.set(...toStop);
  to.set(...fromStop);
  clearResults();
}

const distanceText = (metres) =>
  metres < 1000 ? `${Math.round(metres / 10) * 10} m away` : `${(metres / 1000).toFixed(1)} km away`;

/** Offer the stops nearest to the device as places to travel from. */
function useLocation() {
  const signal = from.restart();
  from.choice = null;
  const show = (text, isError) => signal.aborted || setStatus("from-status", text, isError);
  if (!navigator.geolocation) {
    show("This browser can't share your location. Type a stop name instead.", true);
    return;
  }
  show("Finding stops near you…");
  navigator.geolocation.getCurrentPosition(
    async ({ coords }) => {
      try {
        const places = await get(
          "nearby", { lat: coords.latitude.toFixed(4), lon: coords.longitude.toFixed(4) }, signal);
        if (signal.aborted) return;
        show(places.length ? "Pick a stop near you." : "No stops within 5 km of you.");
        from.offer(places.map((place) => (
          { ...choices(place)[0], detail: distanceText(place.distance_m) })));
      } catch (error) {
        show("Could not find stops near you. Try again in a moment.", true);
      }
    },
    (error) => show(error.code === error.PERMISSION_DENIED
      ? "Allow this page to use your location in the browser, or type a stop name."
      : "Could not find your location. Type a stop name instead.", true),
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 },
  );
}

// ---- Map ----

const TILES = "https://cache.kartverket.no/v1/wmts/1.0.0/topo/default/webmercator/{z}/{y}/{x}.png";
const MAX_ZOOM = 18;
let map = null;

/** One point per platform, or only those in usedIds. The first one carries the name. */
function mapPoints({ label, platforms }, usedIds) {
  return platforms
    .filter((p) => p.lat !== null && p.lon !== null && (!usedIds || usedIds.has(p.quay_id)))
    .map((p, n) => ({ quay: p.quay_id, label, showLabel: n === 0, at: [p.lat, p.lon] }));
}

/** The number of each platform's marker: 1, 2, 3 in the order of the points. */
const numberOf = (points) => new Map(points.map((p, n) => [p.quay, n + 1]));

/** Where a bus stops: the text, if any, and the number of the marker on the map. */
function stopNote(numbers, quay, name, code) {
  const text = [name, code && `platform ${code}`].filter(Boolean).join(", ");
  const note = element("small", `${text || "marker"} `, "stop-name");
  if (numbers.has(quay)) note.append(element("span", numbers.get(quay), "mark"));
  return note;
}

function hideMap() {
  map?.remove();
  map = null;
  $("map-panel").hidden = true;
  setStatus("map-status", "");
}

function showMap(points) {
  hideMap();
  if (!points.length) return;
  $("map-panel").hidden = false;
  // Without wheel zoom, so that scrolling the page does not get stuck on the map.
  map = L.map("map", { scrollWheelZoom: false });
  let loaded = false;
  L.tileLayer(TILES, { maxZoom: MAX_ZOOM, attribution: "© Kartverket" })
    .on("tileload", () => {
      loaded = true;
      setStatus("map-status", "");
    })
    .on("tileerror", () => {
      if (!loaded) setStatus("map-status", "The map could not be loaded.", true);
    })
    .addTo(map);
  points.forEach(({ label, showLabel, at }, n) => {
    const marker = L.marker(at, {
      icon: L.divIcon({ className: "pin", iconSize: [28, 28], html: element("span", n + 1) }),
      title: `${n + 1}: ${label}, zoom in`,
    });
    const zoomIn = () => map.setView(at, MAX_ZOOM);
    marker.on("click", zoomIn);
    marker.on("keypress", (event) => event.originalEvent.key === "Enter" && zoomIn());
    marker.bindTooltip(element("span", label), { permanent: showLabel, direction: "top", offset: [0, -14] });
    marker.addTo(map);
  });
  map.fitBounds(points.map((p) => p.at), { padding: [50, 50], maxZoom: MAX_ZOOM });
}

// ---- Results ----

// Whole minutes, so that planned time + delay always equals the predicted time.
const wholeMinutes = (seconds) => Math.round(seconds / 60) || 0;
const predictedTime = (planned, delaySeconds) =>
  new Date(new Date(planned).getTime() + wholeMinutes(delaySeconds) * 60000);

/** Planned time, predicted time and delay in one cell. */
function timeCell(plannedText, delaySeconds, day, ...notes) {
  const planned = new Date(plannedText);
  const minutes = wholeMinutes(delaySeconds);
  const predicted = predictedTime(planned, delaySeconds);
  const text = minutes === 0 ? "on time" : `${minutes > 0 ? "+" : ""}${minutes} min`;
  const cell = element("td");
  cell.append(
    element("span", clock.format(predicted), "predicted"),
    " ",
    element("span", text, `delay ${minutes > 0 ? "late" : minutes < 0 ? "early" : ""}`),
    element("small", `planned ${clock.format(planned)}`),
  );
  if (osloDate(planned) !== day) cell.append(element("small", shortDay.format(planned)));
  cell.append(...notes.filter(Boolean));
  return cell;
}

function busCells(bus) {
  const headsign = element("td", bus.headsign ?? "", "headsign");
  headsign.append(element("small", bus.history));
  const line = element("td");
  line.append(element("span", bus.line, "line"));
  return [line, headsign];
}

function tripRow(trip, day, numbers) {
  const row = element("tr");
  row.append(
    ...busCells(trip),
    timeCell(trip.planned_departure, trip.departure_delay_s, day, stopNote(numbers, trip.from_quay_id, "", trip.from_platform)),
    timeCell(trip.planned_arrival, trip.arrival_delay_s, day, stopNote(numbers, trip.to_quay_id, "", trip.to_platform)),
  );
  return row;
}

// A bus in a circle
const CHANGE_ICON = "M12 1a11 11 0 1 0 0 22 11 11 0 0 0 0-22Zm0 1.6a9.4 9.4 0 1 1 0 18.8 9.4 9.4 0 0 1 0-18.8ZM8.5 6h7A1.5 1.5 0 0 1 17 7.5v8a1 1 0 0 1-1 1v1h-1.8v-1H9.8v1H8v-1a1 1 0 0 1-1-1v-8A1.5 1.5 0 0 1 8.5 6Zm0 2v3.7h7V8ZM9 13.3v1.4h1.6v-1.4Zm4.4 0v1.4H15v-1.4Z";
const WALK_ICON = "M13.5 5.5a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM9.8 8.9 7 23h2.1l1.8-8 2.1 2v6h2v-7.5l-2.1-2 .6-3A7.3 7.3 0 0 0 19 13v-2a5 5 0 0 1-4.3-2.4l-1-1.6a2 2 0 0 0-1.7-1 2 2 0 0 0-.8.2L6 8.3V13h2V9.6Z";

function icon(path) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const shape = document.createElementNS(svg.namespaceURI, "path");
  shape.setAttribute("d", path);
  shape.setAttribute("fill-rule", "evenodd");
  svg.append(shape);
  return svg;
}

/** Three rows: the first bus, the change, and the second bus. */
function connectionRows({ first, second, walk_m: walk }, day, numbers) {
  const leaves = (ride) => predictedTime(ride.planned_departure, ride.departure_delay_s);
  const arrives = (ride) => predictedTime(ride.planned_arrival, ride.arrival_delay_s);
  const minutes = (start, end) => Math.round((end - start) / 60000);

  const start = element("tr", undefined, "connection");
  start.append(
    ...busCells(first),
    timeCell(first.planned_departure, first.departure_delay_s, day, stopNote(numbers, first.from_quay_id, "", first.from_platform)),
    timeCell(first.planned_arrival, first.arrival_delay_s, day, stopNote(numbers, first.to_quay_id, first.to_name, first.to_platform)),
  );

  const symbol = element("td");
  symbol.append(icon(walk ? WALK_ICON : CHANGE_ICON));
  const facts = element("td");
  facts.colSpan = 3;
  facts.append(
    element("strong", walk ? `${first.to_name} to ${second.from_name}` : first.to_name),
    " ",
    element("span", `${minutes(leaves(first), arrives(first))} min ride`),
    " ",
    ...(walk ? [element("span", `${Math.round(walk / 10) * 10} m walk, ${Math.ceil(walk / 78)} min`), " "] : []),
    element("span", `${minutes(arrives(first), leaves(second))} min to change`),
  );
  const change = element("tr", undefined, "change");
  change.append(symbol, facts);

  const end = element("tr", undefined, "second");
  end.append(
    ...busCells(second),
    timeCell(second.planned_departure, second.departure_delay_s, day, stopNote(numbers, second.from_quay_id, second.from_name, second.from_platform)),
    timeCell(second.planned_arrival, second.arrival_delay_s, day, stopNote(numbers, second.to_quay_id, "", second.to_platform)),
  );
  return [start, change, end];
}

/** The stops where passengers change, each once. Often close together, so without labels. */
function changePoints(connections) {
  const points = new Map();
  const add = (quay, label, lat, lon) => {
    if (points.has(quay) || lat === null || lon === null) return;
    points.set(quay, { quay, label, showLabel: false, at: [lat, lon] });
  };
  for (const { first, second } of connections) {
    add(first.to_quay_id, first.to_name, first.to_lat, first.to_lon);
    add(second.from_quay_id, second.from_name, second.from_lat, second.from_lon);
  }
  return [...points.values()];
}

function arrivalRow(bus, day) {
  const row = element("tr");
  const call = bus.call === "passes" ? null : element("small", bus.call);
  row.append(...busCells(bus), timeCell(bus.planned, bus.predicted_delay_s, day, call, bus.note));
  return row;
}

/** A table with the first results, and a button that adds more. toRow may return several rows. */
function resultList(titles, buses, toRow, name) {
  const table = element("table");
  table.setAttribute("aria-label", name);
  const head = element("tr");
  for (const title of titles) {
    const cell = element("th", title);
    cell.scope = "col";
    head.append(cell);
  }
  table.createTHead().append(head);
  const body = table.createTBody();
  const count = element("p", "", "status");
  count.setAttribute("role", "status");
  const more = element("button", "Load more");
  more.type = "button";
  more.setAttribute("aria-label", `Load more: ${name}`);

  let shown = 0;
  function show(n) {
    const rows = buses.slice(shown, shown + n).flatMap(toRow);
    body.append(...rows);
    shown = Math.min(shown + n, buses.length);
    count.textContent = `Showing ${shown} of ${buses.length}`;
    more.hidden = shown === buses.length;
    return rows[0];
  }

  more.addEventListener("click", () => {
    const first = show(MORE_RESULTS);
    if (more.hidden) {
      // The button is gone, so move keyboard focus to the first new bus.
      first.tabIndex = -1;
      first.focus();
    }
  });
  show(FIRST_RESULTS);
  const list = element("div");
  list.append(table, count, more);
  return list;
}

async function showConnections(params, day, signal) {
  const connections = await get("connections", params, signal);
  if (!connections.length) {
    return { empty: "No buses between these stops in the 24 hours after this time, not even with one change." };
  }
  const points = [
    ...mapPoints(from.choice, new Set(connections.map((c) => c.first.from_quay_id))),
    ...changePoints(connections),
    ...mapPoints(to.choice, new Set(connections.map((c) => c.second.to_quay_id))),
  ];
  const numbers = numberOf(points);
  return {
    intro: "No direct buses, so these trips have one change. ",
    lists: [resultList(
      ["Line", "To", "Departure", "Arrival"],
      connections, (c) => connectionRows(c, day, numbers), "Trips with one change")],
    points,
  };
}

async function showTrips(day, time, signal) {
  const params = { from: from.choice.id, to: to.choice.id, time: `${day}T${time}` };
  const result = await get("trips", params, signal);
  if (!result.trips.length) return showConnections(params, day, signal);
  const points = [
    ...mapPoints(from.choice, new Set(result.trips.map((t) => t.from_quay_id))),
    ...mapPoints(to.choice, new Set(result.trips.map((t) => t.to_quay_id))),
  ];
  const numbers = numberOf(points);
  return {
    lists: [resultList(
      ["Line", "To", "Departure", "Arrival"],
      result.trips, (trip) => tripRow(trip, day, numbers), "Trips")],
    points,
  };
}

async function showArrivals(day, time, signal) {
  const result = await get("arrivals", { stop: stop.choice.id, time: `${day}T${time}` }, signal);
  if (!result.platforms.some((p) => p.arrivals.length)) {
    return { empty: "No buses at this stop in the 24 hours after this time." };
  }
  const points = mapPoints(stop.choice);
  const numbers = numberOf(points);
  if (!hasLetters(result.platforms)) {
    const buses = result.platforms
      .flatMap((p) => p.arrivals.map((bus) => (
        { ...bus, note: points.length > 1 && stopNote(numbers, p.quay_id) })))
      .sort((a, b) => new Date(a.planned) - new Date(b.planned));
    return {
      lists: [resultList(["Line", "To", "Arrival"], buses, (bus) => arrivalRow(bus, day), result.name)],
      points,
    };
  }
  const lists = [];
  for (const platform of result.platforms) {
    const name = platform.code ? `${result.name} ${platform.code}` : result.name;
    if (result.platforms.length > 1) {
      const heading = element("h3", `${name} `);
      if (numbers.has(platform.quay_id)) heading.append(element("span", numbers.get(platform.quay_id), "mark"));
      lists.push(heading);
    }
    lists.push(platform.arrivals.length
      ? resultList(["Line", "To", "Arrival"], platform.arrivals, (bus) => arrivalRow(bus, day), name)
      : element("p", "No buses in the 24 hours after this time.", "status"));
  }
  return { lists, points };
}

const mode = () => document.querySelector("input[name=mode]:checked").value;

function clearResults() {
  loading.abort();
  $("results").hidden = true;
  $("pitch").hidden = false;
  $("lists").replaceChildren();
  hideMap();
}

async function submit(event) {
  event.preventDefault();
  clearResults();
  const planner = mode() === "trip";
  const pickers = planner ? [from, to] : [stop];
  // Check all of them, so that every missing stop gets its message.
  const missing = pickers.filter((p) => !p.require());
  if (missing.length) {
    missing[0].input.focus();
    return;
  }
  loading = new AbortController();
  const { signal } = loading;
  $("results").hidden = false;
  $("pitch").hidden = true;
  $("results-title").textContent = planner
    ? `${from.choice.label} to ${to.choice.label}`
    : stop.choice.label;
  const day = $("date");
  const time = `${$("hour").value}:${$("minute").value}`;
  if (planner && from.choice.place === to.choice.place) {
    setStatus("results-status", "Choose two different stops.", true);
    return;
  }
  setStatus("results-status", "Loading buses…");
  $("results-title").focus();
  await refreshHealth(); // the page may have been open since yesterday
  if (signal.aborted) return;
  if (!day.checkValidity()) {
    setStatus("results-status", `Choose a date from today to ${dayName(day.max)}.`, true);
    return;
  }
  try {
    const { lists, empty, points, intro = "" } = await (planner ? showTrips : showArrivals)(day.value, time, signal);
    if (signal.aborted) return;
    setStatus("results-status",
      empty ?? `${intro}The 24 hours after ${time} on ${dayName(day.value)}`);
    $("lists").replaceChildren(...(lists ?? []));
    showMap(points ?? []);
  } catch (error) {
    if (signal.aborted) return;
    setStatus("results-status", "Could not load the buses. Try again in a moment.", true);
  }
}

function showMode() {
  clearResults();
  for (const field of document.querySelectorAll("[data-mode]")) {
    field.hidden = field.dataset.mode !== mode();
  }
}

/** Allow the dates that have predictions, and move a date that has passed to today. */
function setDateLimits(predictedTo) {
  const field = $("date");
  const today = osloDate(new Date());
  const last = predictedTo ?? addDays(today, DAYS_AHEAD);
  field.min = today;
  field.max = last < today ? today : last;
  if (field.value && field.value < today) field.value = today;
}

let predictedTo = null;
async function refreshHealth() {
  try {
    // A search waits for this, so a slow answer must not hold it up for long.
    const health = await get("health", {}, AbortSignal.timeout(HEALTH_TIMEOUT_MS));
    $("updated").textContent = health.predictions_created_at
      ? `Predictions updated ${dayAndClock.format(new Date(health.predictions_created_at))}`
      : "No predictions yet";
    predictedTo = health.predicted_to;
    if (!health.predictions_created_at) {
      $("stale").textContent = "There are no predictions to show yet.";
    } else {
      const data = health.last_imported_date ? `, with bus data up to ${dayName(health.last_imported_date)}` : "";
      $("stale").textContent = `These predictions may be out of date. They were made ${dayAndClock.format(new Date(health.predictions_created_at))}${data}.`;
    }
    $("stale").hidden = health.status !== "stale";
  } catch (error) {
    $("updated").textContent = "Could not check when the predictions were updated.";
  }
  setDateLimits(predictedTo);
}

const from = stopPicker("from");
const to = stopPicker("to");
const stop = stopPicker("stop");

$("date").value = osloDate(new Date());
// Lists instead of a time field, because browsers show that with AM/PM in some languages.
const [hourNow, minuteNow] = clock.format(new Date()).split(":");
for (const [id, count, now] of [["hour", 24, hourNow], ["minute", 60, minuteNow]]) {
  $(id).append(...Array.from({ length: count }, (_, n) =>
    element("option", String(n).padStart(2, "0"))));
  $(id).value = now;
}

for (const radio of document.querySelectorAll("input[name=mode]")) {
  radio.addEventListener("change", showMode);
}
$("search").addEventListener("submit", submit);
$("swap").addEventListener("click", swapStops);
$("locate").addEventListener("click", useLocation);
showMode();
refreshHealth();
