/**
 * What the cards read from the price sensor: the unit, the quarter-hour series, the state for the
 * price source (total or energy price), the days' references and the home's periods.
 */

import { aggregate, levelOfMany } from "./util.js";

/**
 * Prices in the unit the card is set to: as the integration shows them ("auto"), or always in
 * base currency (€, kr) or subunit (ct, øre). Returns the factor to apply and the unit label.
 */
export function priceUnit(stateObj, setting) {
  const units = stateObj.attributes.outlook_units;
  if (!units) return { factor: 1, unit: stateObj.attributes.unit_of_measurement || "" };
  const target = setting === "base" || setting === "subunit" ? setting : units.display;
  const factor = target === units.display ? 1 : target === "subunit" ? 100 : 0.01;
  return { factor, unit: units[target] };
}

// The decimals Home Assistant shows the price entity with, moved two places for the card's unit
// (ct ↔ €); undefined while the registry doesn't say
export function entityPriceDecimals(hass, entityId, factor) {
  const entry = hass.entities && hass.entities[entityId];
  const precision = entry && entry.display_precision;
  if (typeof precision !== "number") return undefined;
  return Math.max(0, precision + (factor > 1 ? -2 : factor < 1 ? 2 : 0));
}

// The decimals a decimals option sets: the price entity's (`entity`), a fixed number, or
// undefined for the card's own default
export function decimalsSetting(setting, entityPlaces) {
  const value = String(setting);
  if (value === "entity") return entityPlaces;
  return /^\d$/.test(value) ? Number(value) : undefined;
}

// The quarter hours the price forecast sensor predicts from `after` on (where the published prices
// end, so published ones replace predicted ones by themselves), by their start, in the unit the card
// is set to: the price of `source`, and beside the price to pay the feed-in price. Nothing where the
// data don't offer it: no forecast sensor, none for the energy price alone, no units to convert by
export function predictedPrices(forecast, stateObj, setting, source, after) {
  const entries = forecast && forecast.attributes.forecast;
  const units = stateObj && stateObj.attributes.outlook_units;
  if (!Array.isArray(entries) || !units || source === "energy") return undefined;
  // (The sensor lists its prices in the base currency)
  const factor = (setting === "base" || setting === "subunit" ? setting : units.display) === "subunit" ? 100 : 1;
  const field = source === "feed_in" ? "feed_in_price_per_kwh" : "price_per_kwh";
  const prices = new Map();
  const feedIn = new Map();
  let end = after;
  for (const entry of entries) {
    const at = Date.parse(entry.start_time);
    if (!(at >= after) || typeof entry[field] !== "number") continue;
    prices.set(at, entry[field] * factor);
    if (typeof entry.feed_in_price_per_kwh === "number") feedIn.set(at, entry.feed_in_price_per_kwh * factor);
    end = Math.max(end, at + 15 * 60000);
  }
  return prices.size ? { prices, feedIn, end } : undefined;
}

// The slots without a published price filled with the predicted ones, marked and without a level
export function withPredicted(slots, predicted, step, kind) {
  if (!predicted) return slots;
  return slots.map((slot) => {
    if (slot.price !== null) return slot;
    const found = [];
    for (let at = slot.start; at < slot.end; at += step) if (predicted.has(at)) found.push(predicted.get(at));
    return found.length ? { ...slot, price: aggregate(found, kind), level: undefined, predicted: true } : slot;
  });
}

// Every price_* field of an outlook entry, scaled
export function scalePrices(entries, factor) {
  if (factor === 1) return entries;
  return entries.map((entry) =>
    Object.fromEntries(
      Object.entries(entry).map(([key, value]) => [
        key,
        key.startsWith("price_") && typeof value === "number" ? value * factor : value,
      ])
    )
  );
}

// Every quarter hour of the price sensor's outlook (from last night on), in the unit shown, with
// the total prices beside them (the same list unless another price is shown, see priceState) and
// the feed-in prices where the home has them; undefined from an integration without them
export function quarterSeries(stateObj, factor) {
  const series = stateObj.attributes.outlook_quarters;
  if (!series || !Array.isArray(series.prices)) return undefined;
  const scale = (list) => list.map((price) => (typeof price === "number" ? price * factor : null));
  const prices = scale(series.prices);
  return {
    start: Date.parse(series.start),
    step: (series.minutes || 15) * 60000,
    prices,
    totals: series.totals ? scale(series.totals) : prices,
    feedIn: series.feed_in ? scale(series.feed_in) : undefined,
    levels: series.levels || [],
  };
}

// A day's quarter-hour prices, [start, end) of the day, by their position in the series (no date
// formatting per quarter hour)
export function dayQuarterPrices(quarters, [dayStart, dayEnd]) {
  const first = Math.max(0, Math.ceil((dayStart - quarters.start) / quarters.step));
  const stop = Math.min(quarters.prices.length, Math.ceil((dayEnd - quarters.start) / quarters.step));
  return quarters.prices.slice(first, stop);
}

// Which price a card shows: the total, taxes and fees included (default, as Tibber bills it), the
// energy price alone, or what a fed-in kilowatt hour brings (only for a home that feeds in)
export const PRICE_SOURCES = ["total", "energy", "feed_in"];

/**
 * The price sensor as a card showing `source` reads it: as it is for the total price; for the
 * energy price alone or the feed-in price, every price of its outlook (hours, parts of the day,
 * days, yesterday, the quarter hours) and its state taken from those quarter hours. For the energy
 * price, levels, volatility and the periods stay those of the total price, as the integration
 * decides on them, so the colors and marks never disagree with its sensors. Levels, ratings and
 * the best and peak price periods belong to the price to pay, so the feed-in price has none; its
 * own best periods are marked instead (see homePeriods). As it is from an integration that sends
 * no energy prices; nothing for a home without a feed-in price. One object per state, so redraws of
 * the same state compare equal
 */
const SOURCE_STATES = { energy: new WeakMap(), feed_in: new WeakMap() };
export function priceState(stateObj, source) {
  if (!stateObj || !SOURCE_STATES[source]) return stateObj;
  const feedIn = source === "feed_in";
  const attributes = stateObj.attributes;
  const series = attributes.outlook_quarters;
  const values = series && series[source];
  if (!Array.isArray(values)) return feedIn ? undefined : stateObj;
  const start = Date.parse(series.start);
  const step = (series.minutes || 15) * 60000;
  // The price now: the sensor's (energy price only), else the running quarter hour's; never the
  // total beside other prices (unknown then). Read again when the quarter hour has moved on
  const quarter = Math.floor((Date.now() - start) / step);
  const nowState = () => {
    const price = !feedIn && typeof attributes.energy_price === "number" ? attributes.energy_price : values[quarter];
    return typeof price === "number" ? String(price) : "unknown";
  };
  const cached = SOURCE_STATES[source].get(stateObj);
  if (cached) {
    if (cached.quarter !== quarter) {
      cached.quarter = quarter;
      cached.state = { ...cached.state, state: nowState() };
    }
    return cached.state;
  }
  if (!values.some((p) => typeof p === "number")) return feedIn ? undefined : stateObj;
  // The prices from `from` to `to`: their spread, their averages and when the lowest and
  // highest come first; nulls where none is known
  const pricesOf = (from, to) => {
    const inRange = [];
    let low;
    let high;
    for (let i = Math.max(0, Math.ceil((from - start) / step)); i < values.length; i += 1) {
      const at = start + i * step;
      if (at >= to) break;
      const price = values[i];
      if (typeof price !== "number") continue;
      inRange.push(price);
      if (!low || price < low.price) low = { price, at };
      if (!high || price > high.price) high = { price, at };
    }
    if (!inRange.length) {
      return {
        price_mean: null,
        price_median: null,
        price_min: null,
        price_max: null,
        price_min_at: null,
        price_max_at: null,
      };
    }
    return {
      price_mean: aggregate(inRange, "mean"),
      price_median: aggregate(inRange, "median"),
      price_min: low.price,
      price_max: high.price,
      price_min_at: new Date(low.at).toISOString(),
      price_max_at: new Date(high.at).toISOString(),
    };
  };
  // A block's own prices; a day's reference and its extremes' times too, the rest as it was
  const strip = (entry) => (feedIn ? { ...entry, level: undefined, volatility: undefined } : entry);
  // How far a part of the day is known is said of the total: without any price of its own, it says nothing
  const block = ({ price_min_at, price_max_at, ...prices }, entry) => ({
    ...strip(entry),
    ...prices,
    ...(priced(prices) ? {} : { complete: undefined }),
  });
  const day = (prices, entry, reference) => ({
    ...strip(entry),
    ...prices,
    price_reference: reference === "median" ? prices.price_median : prices.price_mean,
  });
  const span = (entry) => pricesOf(Date.parse(entry.start), Date.parse(entry.end));
  // A day without any such price has no span to draw. Hours and parts without stay, as gaps in their
  // strips, unless nothing at all is priced: the cards then say so
  const priced = (entry) => typeof entry.price_mean === "number";
  const blocks = (entries) => (entries || []).map((entry) => block(span(entry), entry));
  const allDays = attributes.outlook_days || [];
  const days = allDays.map((entry) => day(span(entry), entry, entry.reference)).filter(priced);
  let hours = blocks(attributes.outlook_hours);
  let parts = blocks(attributes.outlook_day_parts);
  if (![...hours, ...parts, ...days].some(priced)) hours = parts = [];
  const yesterdayPrices = attributes.outlook_yesterday && span(attributes.outlook_yesterday);
  const yesterday =
    yesterdayPrices && priced(yesterdayPrices)
      ? day(yesterdayPrices, attributes.outlook_yesterday, allDays[0]?.reference)
      : undefined;
  const state = {
    ...stateObj,
    state: nowState(),
    attributes: {
      ...attributes,
      // What the price is made of means the total: the other prices have no parts
      price_source: source,
      energy_price: undefined,
      tax: undefined,
      outlook_hours: hours,
      outlook_day_parts: parts,
      outlook_days: days,
      outlook_yesterday: yesterday,
      // The total prices kept beside them, for what buying costs (see quarterSeries)
      outlook_quarters: { ...series, prices: values, totals: series.prices, levels: feedIn ? [] : series.levels },
    },
  };
  SOURCE_STATES[source].set(stateObj, { quarter, state });
  return state;
}

// The average a card shows: the mean unless it says otherwise ("auto": as set for the
// integration's average sensors, which the days carry)
export function averageKindOf(config, days) {
  return config.average === "auto" ? (days[0] && days[0].reference) || "mean" : config.average;
}

// Each day's average of a kind by date, yesterday's too (after midnight its last hour is still
// shown)
export function dayReferences(stateObj, factor, days, key) {
  const yesterday = stateObj.attributes.outlook_yesterday;
  return Object.fromEntries(
    [...(yesterday ? scalePrices([yesterday], factor) : []), ...days].map((day) => [day.date, day[key]])
  );
}

// A period sensor's periods (today's and tomorrow's) as [start, end], after those that ended
// before today as far back as the outlook reaches (from the price sensor); none without the sensor
function periodSpans(hass, entity, past = []) {
  const stateObj = entity && hass.states[entity];
  if (!stateObj) return [];
  return [...past, ...(stateObj.attributes.periods || [])].map((p) => [Date.parse(p.start), Date.parse(p.end), Boolean(p.forecast)]);
}

// The home's best and peak price periods, or for the feed-in price its best times to feed in (see
// periodSpans)
export function homePeriods(hass, entities, stateObj, config) {
  const past = stateObj.attributes.outlook_past_periods || {};
  const feedIn = stateObj.attributes.price_source === "feed_in";
  // (Those of predicted prices only where the card shows these)
  const shown = (spans) => spans.filter(([, , predicted]) => !predicted || config.price_forecast !== false);
  return {
    best: feedIn ? [] : shown(periodSpans(hass, entities.best, past.best_price)),
    peak: feedIn ? [] : shown(periodSpans(hass, entities.peak, past.peak_price)),
    feed_in: feedIn ? periodSpans(hass, entities.feedIn, past.best_feed_in) : [],
  };
}

// Prices in steps of `size` (a quarter hour or an hour) from `from` to `to`, each with its level:
// the quarter hours in it, aggregated (mean or median); null where there are none
export function quarterSlots(quarters, from, to, size, kind) {
  const slots = [];
  for (let at = from; at < to; at += size) {
    const end = Math.min(at + size, to);
    const prices = [];
    const levels = [];
    for (let time = at; quarters && time < end; time += quarters.step) {
      const index = Math.round((time - quarters.start) / quarters.step);
      if (typeof quarters.prices[index] !== "number") continue;
      prices.push(quarters.prices[index]);
      levels.push(quarters.levels[index]);
    }
    slots.push({ start: at, end, price: prices.length ? aggregate(prices, kind) : null, level: levelOfMany(levels) });
  }
  return slots;
}
