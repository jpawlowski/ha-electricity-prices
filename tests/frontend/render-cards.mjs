// Renders every dashboard card against a fake `hass` and a minimal fake DOM, without any
// dependency, and fails on an exception or on "undefined", "null", "NaN" or "Infinity" in what the
// cards write. Run by tests/test_card_rendering.py: node render-cards.mjs <cards directory> <case>
//
// The fake DOM does not parse HTML: every query finds an element, and everything written as markup,
// text or attribute is collected and searched. That checks the texts, not the layout.

import path from "node:path";
import { pathToFileURL } from "node:url";

const [cardsDir, caseName] = process.argv.slice(2);
const NOW = Date.parse("2027-01-13T12:07:00+01:00");
const QUARTER = 15 * 60000;
const HOUR = 4 * QUARTER;

const RealDate = Date;
globalThis.Date = class extends RealDate {
  constructor(...args) {
    super(...(args.length ? args : [NOW]));
  }
  static now() {
    return NOW;
  }
};

const written = [];
const note = (text) => written.push(String(text));
const failures = [];
const frames = [];
const registry = new Map();

class FakeClassList {
  constructor() {
    this.names = new Set();
  }
  add(...names) {
    names.forEach((n) => this.names.add(n));
  }
  remove(...names) {
    names.forEach((n) => this.names.delete(n));
  }
  contains(name) {
    return this.names.has(name);
  }
  toggle(name, force = !this.names.has(name)) {
    if (force) this.names.add(name);
    else this.names.delete(name);
    return force;
  }
}

class FakeElement {
  constructor(tag = "div") {
    this.localName = tag;
    this.tagName = tag.toUpperCase();
    this.nodeName = this.tagName;
    this.classList = new FakeClassList();
    this.attributes = new Map();
    this.dataset = {};
    this.style = { setProperty: (_, v) => note(v), removeProperty() {}, getPropertyValue: () => "" };
    this.childNodes = [];
    this.children = [];
    this.found = new Map();
    this.isConnected = true;
    this.hidden = false;
    this.html = "";
  }
  set innerHTML(value) {
    this.html = String(value);
    this.found.clear();
    note(value);
  }
  get innerHTML() {
    return this.html;
  }
  set textContent(value) {
    note(value);
  }
  get textContent() {
    return "";
  }
  set title(value) {
    note(value);
  }
  set className(value) {
    note(value);
  }
  setAttribute(name, value) {
    note(value);
    this.attributes.set(name, String(value));
  }
  getAttribute(name) {
    return this.attributes.get(name) ?? null;
  }
  hasAttribute(name) {
    return this.attributes.has(name);
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  toggleAttribute(name, force) {
    if (force) this.attributes.set(name, "");
    else this.attributes.delete(name);
  }
  attachShadow() {
    this.shadowRoot = new FakeElement("shadow-root");
    return this.shadowRoot;
  }
  querySelector(selector) {
    if (!this.found.has(selector)) this.found.set(selector, new FakeElement(selector.match(/^[a-z-]+/)?.[0]));
    return this.found.get(selector);
  }
  querySelectorAll() {
    return [];
  }
  closest() {
    return null;
  }
  contains() {
    return false;
  }
  matches() {
    return false;
  }
  append(...nodes) {
    this.children.push(...nodes);
  }
  prepend() {}
  appendChild(node) {
    this.children.push(node);
    return node;
  }
  insertBefore(node) {
    return node;
  }
  replaceWith() {}
  replaceChildren() {}
  remove() {}
  cloneNode() {
    return new FakeElement(this.localName);
  }
  insertAdjacentHTML(_, html) {
    note(html);
  }
  insertAdjacentElement() {}
  addEventListener() {}
  removeEventListener() {}
  dispatchEvent() {
    return true;
  }
  focus() {}
  blur() {}
  click() {}
  scrollTo() {}
  scrollBy() {}
  scrollIntoView() {}
  showModal() {
    this.open = true;
  }
  showPopover() {}
  hidePopover() {}
  close() {
    this.open = false;
  }
  animate() {
    return { finished: Promise.resolve(), cancel() {} };
  }
  getAnimations() {
    return [];
  }
  setPointerCapture() {}
  releasePointerCapture() {}
  getRootNode() {
    return this;
  }
  getBoundingClientRect() {
    return { left: 0, top: 0, right: 460, bottom: 260, width: 460, height: 260, x: 0, y: 0 };
  }
  get clientWidth() {
    return 460;
  }
  get clientHeight() {
    return 260;
  }
  get offsetWidth() {
    return 0;
  }
  get offsetHeight() {
    return 0;
  }
  getComputedTextLength() {
    return 0;
  }
  get offsetLeft() {
    return 0;
  }
  get scrollWidth() {
    return 460;
  }
  get scrollLeft() {
    return 0;
  }
  set scrollLeft(_) {}
  get firstElementChild() {
    return (this.first ??= new FakeElement());
  }
  get lastElementChild() {
    return (this.last ??= new FakeElement());
  }
  get parentElement() {
    return (this.parent ??= new FakeElement());
  }
  get parentNode() {
    return this.parentElement;
  }
  get content() {
    return (this.fragment ??= new FakeElement("fragment"));
  }
}

const listen = { addEventListener() {}, removeEventListener() {} };
globalThis.ShadowRoot = class {};
globalThis.DOMParser = class {};
globalThis.HTMLElement = class extends FakeElement {};
globalThis.customElements = {
  define: (name, cls) => registry.set(name, cls),
  get: (name) => registry.get(name),
  whenDefined: () => Promise.resolve(),
};
globalThis.document = {
  ...listen,
  createElement: (tag) => (registry.has(tag) ? new (registry.get(tag))() : new FakeElement(tag)),
  createElementNS: (_, tag) => new FakeElement(tag),
  querySelector: () => null,
  body: new FakeElement("body"),
  documentElement: Object.assign(new FakeElement("html"), { lang: "en" }),
};
globalThis.window = {
  ...listen,
  customElements: globalThis.customElements,
  dispatchEvent() {},
  matchMedia: () => ({ matches: false, ...listen }),
  innerWidth: 1000,
  innerHeight: 800,
  localStorage: { getItem: () => null, setItem() {} },
};
globalThis.localStorage = globalThis.window.localStorage;
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "", color: "rgb(0, 0, 0)" });
globalThis.requestAnimationFrame = (callback) => frames.push(callback);
globalThis.cancelAnimationFrame = () => {};
globalThis.ResizeObserver = window.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
globalThis.setTimeout = (callback) => frames.push(callback);
globalThis.setInterval = () => 0;
globalThis.clearTimeout = globalThis.clearInterval = () => {};

// ---- The data

const midnight = Date.parse("2027-01-13T00:00:00+01:00");
const start = midnight - 96 * QUARTER;
const count = 3 * 96;
const iso = (time) => new RealDate(time).toISOString();
const day = (i) => Math.floor(i / 96); // 0 yesterday, 1 today, 2 tomorrow
const wave = (i) => Math.sin(((i % 96) / 96) * 2 * Math.PI);

const SERIES = {
  // A fixed tariff: one price, always normal, and the entities that would say nothing are disabled
  fixed: { total: () => 30, energy: () => 12, feed_in: () => 8, level: () => "normal", fixed: true },
  normal: { total: (i) => 30 + 10 * wave(i), energy: (i) => 12 + 8 * wave(i), feed_in: (i) => 8 + 6 * wave(i) },
  // The morning with the price forecast on: nothing of tomorrow published, six days predicted
  forecast: {
    total: (i) => (day(i) === 2 ? null : 30 + 10 * wave(i)),
    energy: (i) => (day(i) === 2 ? null : 12 + 8 * wave(i)),
    feed_in: (i) => (day(i) === 2 ? null : 8 + 6 * wave(i)),
    predicted: true,
  },
  negative: { total: (i) => -5 + 3 * wave(i), energy: (i) => -12 + 8 * wave(i), feed_in: (i) => -8 + 6 * wave(i) },
  constant: { total: () => 30, energy: () => 12, feed_in: () => 7.78 },
  zero: { total: () => 0, energy: () => 0, feed_in: () => 0 },
  // No price for tomorrow, and none for yesterday
  gaps: {
    total: (i) => 30 + 10 * wave(i),
    energy: (i) => (day(i) === 2 ? null : 12 + 8 * wave(i)),
    feed_in: (i) => (day(i) === 1 ? 8 + 6 * wave(i) : null),
  },
  // A contract that has just started: no price levels, or only from noon today on
  no_levels: { total: (i) => 30 + 10 * wave(i), energy: () => 12, feed_in: () => 8, level: () => null },
  levels_start: {
    total: (i) => 30 + 10 * wave(i),
    energy: () => 12,
    feed_in: () => 8,
    level: (i) => (i < 96 + 48 ? null : "cheap"),
  },
  // Nothing for today
  today_missing: {
    total: (i) => 30 + 10 * wave(i),
    energy: (i) => (day(i) === 1 ? null : 12),
    feed_in: (i) => (day(i) === 1 ? null : 8 + 6 * wave(i)),
  },
};

function makeHass(series) {
  const levelAt = series.level || (() => "cheap");
  const list = (value) => Array.from({ length: count }, (_, i) => value(i));
  const prices = list(series.total);
  const block = (from, to, extra = {}) => {
    const values = prices.slice((from - start) / QUARTER, (to - start) / QUARTER).filter((v) => v !== null);
    const sorted = [...values].sort((a, b) => a - b);
    const mean = values.reduce((a, b) => a + b, 0) / values.length;
    return {
      start: iso(from),
      end: iso(to),
      price_mean: mean,
      price_median: sorted[sorted.length >> 1],
      price_min: sorted[0],
      price_max: sorted[sorted.length - 1],
      price_min_at: iso(from + values.indexOf(sorted[0]) * QUARTER),
      price_max_at: iso(from + values.indexOf(sorted[sorted.length - 1]) * QUARTER),
      level: levelAt(Math.round((from - start) / QUARTER)),
      volatility: "low",
      ...extra,
    };
  };
  const daily = (i) => {
    const entry = block(start + i * 96 * QUARTER, start + (i + 1) * 96 * QUARTER);
    return { ...entry, date: `2027-01-${12 + i}`, reference: "mean", price_reference: entry.price_mean };
  };
  const hours = [];
  for (let at = midnight + 11 * HOUR; at < midnight + 48 * HOUR; at += HOUR) hours.push(block(at, at + HOUR));
  const parts = ["morning", "day", "evening", "night"].map((part, i) =>
    block(midnight + (6 + 6 * i) * HOUR, midnight + (12 + 6 * i) * HOUR, { part, complete: true })
  );
  const spans = [
    [NOW - HOUR, NOW + HOUR],
    [midnight + 42 * HOUR, midnight + 44 * HOUR],
  ].map(([a, b]) => ({ start: iso(a), end: iso(b) }));
  const published = (entry) => !series.predicted || Date.parse(entry.start) < midnight + 24 * HOUR;
  const entities = {};
  const states = {};
  const add = (key, id, state, attributes) => {
    entities[id] = { entity_id: id, platform: "electricity_prices", device_id: "home", translation_key: key };
    states[id] = { entity_id: id, state, attributes };
  };
  add("current_interval_price", "sensor.price", String(prices[96 + 48]), {
    unit_of_measurement: "ct/kWh",
    home_time_zone: "Europe/Berlin",
    outlook_units: { display: "subunit", base: "€/kWh", subunit: "ct/kWh" },
    outlook_hours: hours.filter(published),
    outlook_day_parts: parts.filter(published),
    outlook_days: series.predicted ? [daily(1)] : [daily(1), daily(2)],
    outlook_yesterday: daily(0),
    outlook_day_part_hours: {},
    outlook_past_periods: {},
    outlook_quarters: {
      start: iso(start),
      minutes: 15,
      prices,
      energy: list(series.energy),
      feed_in: list(series.feed_in),
      levels: list(levelAt),
    },
  });
  add("best_price_period", "binary_sensor.best", "on", { periods: spans });
  add("peak_price_period", "binary_sensor.peak", "off", { periods: [] });
  add("best_feed_in_period", "binary_sensor.feed_in", "on", { periods: spans });
  add("tomorrow_data_available", "binary_sensor.tomorrow", series.predicted ? "off" : "on", {});
  if (series.predicted) {
    const forecast = Array.from({ length: 6 * 96 }, (_, i) => ({
      start_time: iso(midnight + 24 * HOUR + i * QUARTER),
      // In the base currency, as the sensor lists them
      price_per_kwh: (60 + 20 * wave(i)) / 100,
      feed_in_price_per_kwh: (9 + 6 * wave(i)) / 100,
      forecast: true,
    }));
    add("price_forecast", "sensor.forecast", forecast[forecast.length - 1].start_time, { forecast });
  }
  add("current_price_trend", "sensor.trend", "rising", { icon: "mdi:trending-up" });
  // A battery on a device of its own, reached through the home's
  entities["sensor.battery"] = {
    entity_id: "sensor.battery",
    platform: "electricity_prices",
    device_id: "battery",
    translation_key: "battery_recommendation",
  };
  const blocks = ["charge", "hold", "normal", "feed"].map((state, i) => ({
    start: iso(midnight + (12 + 3 * i) * HOUR),
    end: iso(midnight + (15 + 3 * i) * HOUR),
    state,
    reason: "cheap_charge",
    numbers: {},
  }));
  states["sensor.battery"] = {
    entity_id: "sensor.battery",
    state: "charge",
    attributes: {
      reason: "Because it is <cheap>.",
      plan: blocks,
      soc_forecast: Array.from({ length: 48 }, (_, i) => [iso(midnight + 12 * HOUR + i * QUARTER), 20 + i]),
    },
  };
  if (series.fixed) {
    for (const id of ["binary_sensor.best", "binary_sensor.peak", "binary_sensor.feed_in", "sensor.trend"]) {
      delete entities[id];
      delete states[id];
    }
  }
  return {
    language: "en",
    locale: { language: "en" },
    config: { time_zone: "Europe/Berlin" },
    themes: {},
    entities,
    states,
    devices: { home: { name: "Home" }, battery: { name: "Battery", via_device_id: "home" } },
    callWS: () => new Promise(() => {}),
    connection: {
      subscribeMessage: () => Promise.resolve(() => {}),
      sendMessagePromise: () => new Promise(() => {}),
      ...listen,
    },
  };
}

// ---- The run

const CARDS = [
  ["electricity-prices-chart-card", {}],
  ["electricity-prices-chart-card", { views: ["later", "tomorrow"], feed_in_line: true }],
  ["electricity-prices-chart-card", { feed_in_line: true, header: "dial" }],
  ["electricity-prices-forecast-card", {}],
  ["electricity-prices-now-card", {}],
  ["electricity-prices-now-card", { style: "gauge" }],
  ["electricity-prices-now-card", { style: "clock" }],
  ["electricity-prices-energy-card", {}],
];

const flush = () => {
  for (let round = 0; frames.length && round < 20; round += 1) frames.splice(0).forEach((callback) => callback());
  frames.length = 0;
};

function attempt(label, run) {
  try {
    run();
    flush();
  } catch (error) {
    failures.push(`${label}: ${error.stack.split("\n").slice(0, 4).join(" | ")}`);
  }
}

// Every detail a tap can open, and every slot the chart's cursor can rest on
function explore(label, element) {
  for (const i of (element._details || []).keys()) {
    attempt(`${label}, details ${i}`, () => element._openDetails(i, new FakeElement()));
  }
  for (const i of (element._dayDetails || []).keys()) {
    attempt(`${label}, day ${i}`, () => element._openDayDetails(i, new FakeElement()));
  }
  const slots = element._geo?.slots || [];
  for (let i = 0; i < slots.length; i += 7) {
    attempt(`${label}, cursor ${i}`, () => {
      element._cursor = i;
      element._drawCursor();
    });
  }
}

function search(label) {
  const feedIn = label.endsWith(" feed_in");
  const fixed = caseName === "fixed" && !feedIn;
  for (const text of written.splice(0)) {
    const visible = text.replace(/<style[\s\S]*?<\/style>/g, "");
    // Words for a price to pay, which mean nothing for what you are paid
    const said = visible.replace(/(id|style|class|fill|stroke|data-[\w-]+)="[^"]*"|var\([^)]*\)*/g, "");
    const buying = feedIn && said.match(/.{0,60}(cheap|expensive|dearer).{0,40}/i);
    if (buying) failures.push(`${label}: buyer's words in …${buying[0]}…`);
    // With one price there is nothing to wait for and nothing cheap to name
    const advice = fixed && said.match(/.{0,60}(\bwait\b|cheap from|cheapest from|gets cheaper|cheaper from|in \d[\d.]* (h|hr|min)\b).{0,40}/i);
    if (advice) failures.push(`${label}: advice to wait in …${advice[0]}…`);
    const found = visible.match(/.{0,60}(?<![\w-])(undefined|null|NaN|Infinity)(?![\w-]).{0,40}/);
    if (found) failures.push(`${label}: "${found[1]}" in …${found[0]}…`);
  }
}

await import(pathToFileURL(path.resolve(cardsDir, "electricity-prices-cards.js")));
const nowCard = await import(pathToFileURL(path.resolve(cardsDir, "now-card.js")));
flush();
written.length = 0;

const hass = makeHass(SERIES[caseName]);
for (const source of ["total", "energy", "feed_in"]) {
  for (const [tag, options] of CARDS) {
    // The energy card refuses the feed-in price
    if (source === "feed_in" && tag === "electricity-prices-energy-card") continue;
    const label = `${tag} ${JSON.stringify(options)} ${source}`;
    attempt(label, () => {
      const element = new (registry.get(tag))();
      element.setConfig({ device_id: "home", price_source: source, ...options });
      element.hass = hass;
      flush();
      explore(label, element);
    });
    search(label);
  }
  const label = `tile feature ${source}`;
  attempt(label, () => {
    const feature = new (registry.get("electricity-prices-outlook-feature"))();
    feature.setConfig({ price_source: source });
    feature.hass = hass;
    feature.stateObj = hass.states["sensor.price"];
  });
  search(label);
}

// The energy card with its curves names predicted prices too
if (caseName === "forecast") {
  attempt("energy card, predicted prices", () => {
    const element = new (registry.get("electricity-prices-energy-card"))();
    element.setConfig({ device_id: "home", views: ["tomorrow"] });
    element.hass = makeHass(SERIES.forecast);
    flush();
    const tomorrow = midnight + 24 * HOUR;
    element._solar = {
      forecast: new Map([[tomorrow + 12 * HOUR, 2]]),
      actual: new Map(),
      charge: new Map(),
      discharge: new Map(),
      grid_import: new Map(),
      grid_export: new Map(),
      hasSources: true,
    };
    element._loadSolar = () => {};
    written.length = 0;
    element._render();
    const head = written.join(" ");
    expect("the head says the prices are predicted", /Price[^<]*· Forecast/.test(head));
    written.length = 0;
    element._drawCursorTag(new FakeElement("g"), element._geo.slots[12], 100);
    expect("the cursor's balloon too", written.some((text) => /ct\/kWh · Forecast/.test(text)));
  });
  written.length = 0;
}

// Predicted prices: drawn and named where the published ones end, and never part of today
if (caseName === "forecast") {
  const chart = (config, series = SERIES.forecast) => {
    const element = new (registry.get("electricity-prices-chart-card"))();
    element.setConfig({ device_id: "home", ...config });
    element.hass = makeHass(series);
    flush();
    return element;
  };
  const plot = (element) => element.shadowRoot.querySelector(".plot").innerHTML;
  attempt("predicted prices", () => {
    const tomorrow = chart({ views: ["tomorrow"] });
    expect("tomorrow is drawn", plot(tomorrow).includes('class="line predicted"'));
    expect("and named", plot(tomorrow).includes(">Forecast</text>"));
    expect("without a level", !/class="line"[ ]/.test(plot(tomorrow)));
    expect("without cheapest or dearest marks", !plot(tomorrow).includes("extreme-label"));
    expect("said to screen readers", tomorrow.shadowRoot.querySelector(".plot").getAttribute("aria-label").includes("predicted"));
    // (The fake DOM can't lay out the cursor's tag: the line above the curve alone)
    tomorrow._readout(tomorrow._geo.slots[40], 40, { live: false, reading: true });
    const said = tomorrow.shadowRoot.querySelector(".plot").getAttribute("aria-valuetext");
    expect("said at the point", said.includes("Predicted price") && said.includes("ct/kWh"));
    expect("off per card", !plot(chart({ views: ["today", "tomorrow"], price_forecast: false })).includes("predicted"));
    const today = plot(chart({ views: ["today"] }));
    expect("today is as without a forecast", today === plot(chart({ views: ["today"], price_forecast: false })));
    expect("an outlook to the end of tomorrow", plot(chart({ views: ["outlook"] })).includes('class="line predicted"'));
    expect("the days after on request", chart({ views: ["today", "later"] })._views.includes("later"));
    expect("but not by default", !chart({})._views.includes("later"));
    const published = chart({ views: ["today", "later", "tomorrow"] }, SERIES.normal);
    expect("no such view without a forecast", !published._views.includes("later"));
    const row = (config) => {
      const element = new (registry.get("electricity-prices-forecast-card"))();
      element.setConfig({ device_id: "home", ...config });
      element.hass = makeHass(SERIES.forecast);
      flush();
      return element.shadowRoot.querySelector("ha-card").innerHTML;
    };
    expect("tomorrow's row says what is predicted", row({}).includes('class="predicted-note">Forecast: '));
    expect("also where the card would hide it", row({ days: { tomorrow_pending: "hide" } }).includes("predicted-note"));
    expect("off per forecast card", !row({ price_forecast: false }).includes("predicted-note"));
    const later = chart({ views: ["later"] });
    const summed = later.shadowRoot.querySelector(".plot").getAttribute("aria-valuetext");
    expect("the days after are not named after their first day", summed.startsWith("Later · "));
    for (const pending of ["yesterday", "hide"]) {
      const views = chart({ views: ["today", "tomorrow"], tomorrow_pending: pending })._views;
      expect(`a predicted tomorrow counts as there (${pending})`, views.join() === "today,tomorrow");
    }
    const ring = chart({ views: ["outlook"], header: "dial" });
    expect("the ring measures published prices only", ring._geo.valueMax <= 40);
    const nothing = chart({ views: ["later"] }, SERIES.normal);
    expect("says that there is no forecast", plot(nothing).includes("No price forecast"));
    const label = (element) => element.shadowRoot.querySelector(".plot").getAttribute("aria-label");
    expect("no predicted prices said where a view has none", !label(chart({ views: ["today"] })).includes("predicted"));
    expect("nothing predicted of the energy price", !plot(chart({ views: ["outlook"], price_source: "energy" })).includes("predicted"));
  });
  search("predicted prices");
}

// The energy card says where the Energy dashboard has nothing it adds, and shows made-up curves in
// the card picker only
const energy = async ({ sources, resources, fail, picker, preview, admin = true }) => {
  const hass = makeHass(SERIES[caseName]);
  hass.user = { is_admin: admin };
  hass.callWS = ({ type }) => {
    if (type !== "energy/get_prefs") return Promise.resolve({});
    // Home Assistant 2027.1 answers with `sources` beside the old `energy_sources`
    const answer = { energy_sources: sources || [], ...(resources && { sources: resources }) };
    return fail ? Promise.reject({ code: fail }) : Promise.resolve(answer);
  };
  // Each run asks anew: the answer is shared by time zone for a while
  hass.states["sensor.price"].attributes.home_time_zone = energy.zones.shift();
  const element = new (registry.get("electricity-prices-energy-card"))();
  element.setConfig({ device_id: "home" });
  if (picker) element.parent = { localName: "hui-card-picker" };
  if (preview) element.preview = true;
  element.hass = hass;
  for (let round = 0; round < 5; round += 1) {
    flush();
    await new Promise((resolve) => setImmediate(resolve));
  }
  const note = element.shadowRoot.querySelector(".energy-note");
  return { note: note.hidden ? "" : note.innerHTML, element };
};
energy.zones = ["Europe/Stockholm", "Europe/Paris", "Europe/Madrid", "Europe/Rome", "Europe/Vienna", "Europe/Prague", "Europe/Warsaw"];
if (caseName === "normal") {
  try {
    const none = await energy({ sources: [] });
    expect("says what is missing, with the way there", none.note.includes("no solar panels") && none.note.includes('href="/config/energy"'));
    expect("no setup at all counts too", (await energy({ fail: "not_found" })).note.includes("no solar panels"));
    expect("a failed request says nothing", (await energy({ fail: "timeout" })).note === "");
    expect("nothing to say with a battery", (await energy({ sources: [{ type: "battery" }] })).note === "");
    const stored = await energy({ resources: [{ resource: "electricity", type: "storage" }] });
    expect("nor with a battery as 2027.1 names it", stored.note === "");
    // (The picker hands the card its config and `hass`, and never sets `preview`)
    const picked = await energy({ sources: [], picker: true });
    expect("the picker shows an example and says so", picked.note.includes("Example") && picked.element._availableSeries().includes("charge"));
    expect("beside the editor the home's own data", !(await energy({ sources: [], preview: true })).note.includes("Example"));
  } catch (error) {
    failures.push(`energy card sources: ${error.stack}`);
  }
  search("energy card sources");
}

// Home Assistant sets the page's language after this module has loaded, and the picker reads the
// names when it opens
if (caseName === "normal") {
  document.documentElement.lang = "de";
  const card = window.customCards.find((each) => each.type === "electricity-prices-energy-card");
  expect("the picker reads the card's name in the page's language", card.name === "Strompreise mit Solar & Batterie");
  expect("and its description", card.description.startsWith("Das Preisdiagramm"));
  expect("and the feature's name", window.customCardFeatures[0].name === "Preisvorschau");
  document.documentElement.lang = "en";
  written.length = 0;
}

// The now card's extra value: any sensor beside the price, nothing for one without a value
function extraHass(state) {
  const hass = makeHass(SERIES[caseName]);
  const id = "sensor.co2_intensity";
  hass.entities = {
    ...hass.entities,
    [id]: { entity_id: id, platform: "co2signal", translation_key: "carbon_intensity" },
    "sensor.fossil": { entity_id: "sensor.fossil", platform: "co2signal", translation_key: "fossil_fuel_percentage" },
  };
  if (state !== undefined) {
    const attributes = { unit_of_measurement: "gCO2eq/kWh", friendly_name: "CO2 <intensity>" };
    hass.states[id] = { entity_id: id, state, attributes };
  }
  return hass;
}

function expect(label, holds) {
  if (!holds) failures.push(`${label}: not as expected`);
}

for (const style of ["tile", "gauge", "clock"]) {
  for (const [name, state, shown] of [["present", "231", true], ["unavailable", "unavailable", false], ["unknown", "unknown", false], ["missing", undefined, false]]) {
    const label = `extra value ${style} ${name}`;
    attempt(label, () => {
      const element = new (registry.get("electricity-prices-now-card"))();
      element.setConfig({ device_id: "home", style, extra_entity: "sensor.co2_intensity" });
      element.hass = extraHass(state);
      flush();
      const html = element.shadowRoot.querySelector("ha-card").innerHTML;
      expect(label, html.includes('data-more="sensor.co2_intensity"') === shown);
      expect(label, html.includes("231 gCO2eq/kWh") === shown);
      // A name is text, never markup
      expect(label, html.includes("CO2 &lt;intensity&gt;") === shown && !html.includes("<intensity>"));
      // It is left alone where nothing is picked
      const plain = new (registry.get("electricity-prices-now-card"))();
      plain.setConfig({ device_id: "home", style });
      plain.hass = extraHass(state);
      flush();
      expect(label, !plain.shadowRoot.querySelector("ha-card").innerHTML.includes("data-more"));
    });
    search(label);
  }
}

// Only the CO2 intensity is offered: the share of fossil fuels is another thing
attempt("extra value suggestion without the intensity", () => {
  const hass = extraHass("231");
  delete hass.entities["sensor.co2_intensity"];
  expect("offers no other sensor of co2signal", nowCard.suggestedExtraEntity(hass) === "");
});

// The button saves what its label names, also after the sensors changed under an open editor
const editors = await import(pathToFileURL(path.resolve(cardsDir, "editors.js")));
editors.registerEditors();
attempt("extra value suggestion button", () => {
  const editor = new (registry.get("electricity-prices-now-card-editor"))();
  editor.shadowRoot = new FakeElement("shadow-root");
  const button = editor.shadowRoot.querySelector(".suggest");
  let click;
  button.addEventListener = (_, listener) => (click = listener);
  const saved = [];
  editor._changed = (config) => saved.push(config.extra_entity);
  editor._form = new FakeElement("ha-form");
  editor._config = { device_id: "home" };
  editor._hass = extraHass("231");
  editor._setUp();
  editor._update();
  // Another sensor takes the place of the one offered
  const hass = extraHass("231");
  delete hass.entities["sensor.co2_intensity"];
  hass.entities["sensor.other"] = { entity_id: "sensor.other", platform: "co2signal", translation_key: "carbon_intensity" };
  written.length = 0;
  editor.hass = hass;
  expect("the label follows", written.some((text) => text.includes("sensor.other")));
  click();
  expect("saves what the label names", saved[0] === button.dataset.entity && saved[0] === "sensor.other");
});
written.length = 0;

// In the tile the extra value gives way before the price does, and the chart button's room is kept once
attempt("extra value leaves the price its room", () => {
  const element = new (registry.get("electricity-prices-now-card"))();
  element.setConfig({ device_id: "home", extra_entity: "sensor.co2_intensity" });
  element.hass = extraHass("231");
  flush();
  const style = element.shadowRoot.innerHTML;
  const rule = (selector) => style.split(`${selector} {`)[1]?.split("}")[0] || "";
  const tile = rule("ha-card.is-now-card.is-tile.has-extra > .now-tile");
  expect("the price keeps its width", tile.includes("min-width: min-content"));
  const withButton = "ha-card.is-now-card.is-tile.has-extra.has-chart-button > .now-tile";
  expect("the button's room is not kept twice", rule(withButton).includes("padding-right: 10px"));
  // Where the value is left out, the tile keeps the button's room itself again
  expect("the room comes back", style.includes(`${withButton} { padding-right: 44px; }`));
  expect("the line below the price fills the tile", rule("ha-card.is-now-card.is-tile.has-extra .now-text").includes("flex: 1 1 0"));
  expect("the value shrinks", rule("ha-card.is-now-card.is-tile .now-extra").includes("flex: 0 1 auto"));
});
written.length = 0;

attempt("extra value suggestion", () => {
  const { suggestedExtraEntity } = nowCard;
  expect("suggests the CO2 intensity", suggestedExtraEntity(extraHass("231")) === "sensor.co2_intensity");
  expect("suggests nothing without it", suggestedExtraEntity(makeHass(SERIES[caseName])) === "");
});

// What a forecast detail advises: whether waiting pays, and from when
function advice(language, kind, prices, tapped) {
  const hass = makeHass(SERIES.normal);
  hass.language = hass.locale.language = language;
  const { attributes } = hass.states["sensor.price"];
  const key = kind === "hours" ? "outlook_hours" : "outlook_day_parts";
  const at = (hour) => midnight + hour * HOUR;
  const list = attributes[key];
  // The parts reach one further than the data above, to the next morning
  if (kind === "parts") list.push({ ...list[0], start: iso(at(30)), end: iso(at(36)) });
  attributes[key] = list.map((block) => ({ ...block, price_mean: prices[(Date.parse(block.start) - midnight) / HOUR] ?? 25 }));
  const element = new (registry.get("electricity-prices-forecast-card"))();
  element.setConfig({ device_id: "home" });
  element.hass = hass;
  flush();
  written.length = 0;
  element._openDetails(element._detailIndex.get(`${kind}|${at(tapped)}`), new FakeElement());
  flush();
  const sentences = /(?:Waiting pays|Warten lohnt sich|Nothing cheaper|No later)[^<]*?\.(?= |<|$)/g;
  return [...new Set(written.splice(0).flatMap((text) => text.match(sentences) || []))].join(" ");
}

if (caseName === "normal") {
  const night = (...values) => Object.fromEntries(values.map((value, i) => [24 + i, value]));
  const later = (when, percent) => `Waiting pays: ${when}, it's ${percent} cheaper.`;
  const soon = (when, percent, best, bestPercent) =>
    `Waiting pays: ${when}, it's already ${percent} cheaper, and cheapest ${best} (${bestPercent}).`;
  for (const [name, expected, ...of] of [
    ["an earlier hour brings most of it", soon("Thursday from 00:00", "20%", "from 03:00", "24%"), "en", "hours", night(19.5, 19.7, 19.6, 18.65), 12],
    ["on the same day", soon("today from 15:00", "20%", "from 17:00", "24%"), "en", "hours", { 15: 19.5, 16: 19.5, 17: 18.65 }, 12],
    ["a short dip", later("Thursday from 03:00", "24%"), "en", "hours", night(19.5, 24, 24, 18.65), 12],
    ["exactly 80 %", soon("Thursday from 00:00", "16%", "from 01:00", "20%"), "en", "hours", { 12: 25.3, ...night(21.3, 20.3) }, 12],
    ["just below 80 %", later("Thursday from 01:00", "20%"), "en", "hours", night(21.1, 20), 12],
    ["equal percentages", later("Thursday from 00:00", "24%"), "en", "hours", night(18.7, 18.65), 12],
    ["the first part that fits", soon("this evening", "20%", "Thursday morning", "24%"), "en", "parts", { 18: 19.5, 24: 24, 30: 18.65 }, 12],
    ["a later part that fits", soon("Thursday night", "20%", "Thursday morning", "24%"), "en", "parts", { 18: 24, 24: 19.5, 30: 18.65 }, 12],
    ["down to a price below zero", later("today from 15:00", "23 ct"), "en", "hours", { 12: 20, 15: -3 }, 12],
    ["a percentage that says nothing", later("today from 15:00", "21 ct"), "en", "hours", { 12: 1, 15: -20 }, 12],
    ["German", "Warten lohnt sich: Schon Donnerstag ab 00:00 ist es 20 % günstiger, am günstigsten ab 03:00 (24 %).", "de", "hours", night(19.5, 19.7, 19.6, 18.65), 12],
  ]) {
    attempt(`advice, ${name}`, () => {
      const said = advice(...of).replace(/\u00a0/g, " ");
      expect(`advice, ${name}: ${said}`, said === expected.replace(/\u00a0/g, " "));
    });
  }
  // Nothing cheaper later, as with one price around the clock: no advice to wait
  for (const kind of ["hours", "parts"]) {
    attempt(`advice, nothing cheaper (${kind})`, () => {
      const said = advice("en", kind, {}, 12);
      expect(`advice, nothing cheaper: ${said}`, !said.includes("Waiting pays"));
    });
  }
}

if (caseName === "normal") {
  const { fixedPriceFormat, isStepInPrice, shownChange, stepInPrice } = await import(pathToFileURL(path.join(cardsDir, "util.js")));
  const hass = makeHass(SERIES.normal);
  const format = fixedPriceFormat(hass, 0);
  expect("no minus on a price rounded to zero", format(-0.3) === "0" && format(-3) === "-3");
  expect("a step up from below zero", stepInPrice(hass, -2, 1, "ct/kWh") === "+3 ct");
  expect("a step down to below zero", stepInPrice({ ...hass, locale: { number_format: "decimal_comma" } }, 0.3, -0.1, "€/kWh") === "\u22120,40 €");
  expect("a change from zero has a direction", shownChange(-3, 0, format) < 0 && shownChange(0.2, 0, format) === 0);
  expect("a percentage up to 1000 %", !isStepInPrice(1, 10.9) && isStepInPrice(1, 11));
  expect("and only between prices above zero, or down to it", isStepInPrice(0, 1) && isStepInPrice(1, -1) && !isStepInPrice(1, 0));
}

// The time never two bare digits beside a price of two digits; in the details it is the axis below
if (caseName === "normal") {
  attempt("times and prices", () => {
    const element = new (registry.get("electricity-prices-forecast-card"))();
    element.setConfig({ device_id: "home" });
    element.hass = makeHass(SERIES.normal);
    flush();
    const strip = written.splice(0).join("");
    expect("the hour strip names an hour 13:00", /class="name"[^>]*>13:00</.test(strip));
    for (const [kind, at, time] of [
      ["hours", midnight + 13 * HOUR, "13:15"],
      ["parts", midnight + 12 * HOUR, "13:00"],
    ]) {
      element._openDetails(element._detailIndex.get(`${kind}|${at}`), new FakeElement());
      flush();
      const columns = written.splice(0).join("").split('<div class="zcol').slice(1);
      expect(`${kind}: ${time} in the details`, columns.some((column) => column.includes(`class="zlabel">${time}<`)));
      expect(
        `${kind}: price, bar, time from top to bottom`,
        columns.length > 0 &&
          columns.every((column) => {
            const [label, graph, value] = ["zlabel", "zgraph", "zvalue"].map((name) => column.indexOf(`class="${name}"`));
            return value >= 0 && value < graph && graph < label;
          })
      );
    }
  });
}

if (failures.length) {
  console.error([...new Set(failures)].slice(0, 40).join("\n"));
  process.exit(1);
}
process.exit(0);
