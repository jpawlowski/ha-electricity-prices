/**
 * The battery's plan as the energy card shows it: what the recommendation sensor of a battery says,
 * a thin band with its states, the charge it expects as a quiet line and one sentence in words.
 * The reason in the sentence is the sensor's own (`reason`), in the language of Home Assistant.
 */

import { HOUR_MS, QUARTER_MS, escapeHtml, fill, formatPercent } from "./util.js";

export const BATTERY_BAND_ROOM = 18;
const BAND_HEIGHT = 14;
// Blue, grey and orange: apart from each other also without telling red from green, and the hold
// hatched besides. Light and dark theme. Normal stays empty
const PLAN_COLORS = {
  charge: ["#1e88e5", "#64b5f6"],
  hold: ["#757575", "#bdbdbd"],
  feed: ["#ef6c00", "#ffb74d"],
  normal: ["#757575", "#bdbdbd"],
};

export function planColor(state, dark) {
  return (PLAN_COLORS[state] || PLAN_COLORS.normal)[dark ? 1 : 0];
}

// The recommendation sensor of a battery of this home (its device is reached through the home's);
// with several batteries the first by entity ID
export function findBattery(hass, homeDevice) {
  if (!homeDevice || !hass.devices) return undefined;
  return Object.values(hass.entities || {})
    .filter(
      (e) =>
        e.platform === "electricity_prices" &&
        e.translation_key === "battery_recommendation" &&
        hass.devices[e.device_id]?.via_device_id === homeDevice
    )
    .map((e) => e.entity_id)
    .sort()[0];
}

// The plan from now on: { blocks: [{ start, end, state }], soc: [[time, percent]], reason };
// undefined where the sensor has none that still runs
export function batteryPlan(stateObj, now) {
  const attributes = stateObj?.attributes;
  if (!Array.isArray(attributes?.plan)) return undefined;
  const blocks = attributes.plan
    .map((b) => ({ start: Date.parse(b.start), end: Date.parse(b.end), state: b.state }))
    .filter((b) => b.end > now && b.state in PLAN_COLORS);
  if (!blocks.length || blocks[0].start > now) return undefined;
  // (A charge is expected at the end of its quarter hour)
  const soc = (attributes.soc_forecast || [])
    .map(([start, percent]) => [Date.parse(start) + QUARTER_MS, Number(percent)])
    .filter(([time, percent]) => time > now && Number.isFinite(percent));
  return { blocks, soc, reason: typeof attributes.reason === "string" ? attributes.reason : "" };
}

// What the plan says for a moment: its state and the charge expected then; undefined outside it
export function planAt(plan, time) {
  const block = plan?.blocks.find((b) => time >= b.start && time < b.end);
  if (!block) return undefined;
  const next = plan.soc.findIndex(([at]) => at >= time);
  let percent = next < 0 ? undefined : plan.soc[next][1];
  if (next > 0) {
    const [[t0, v0], [t1, v1]] = [plan.soc[next - 1], plan.soc[next]];
    percent = v0 + ((v1 - v0) * (time - t0)) / (t1 - t0);
  }
  return { state: block.state, percent };
}

// A plan for the card picker: charged in the cheap hours of the night and at noon, held before
// the evening, then used
export function samplePlan(from, now) {
  const hours = [
    [1, 5, "charge"],
    [5, 6, "hold"],
    [6, 13, "normal"],
    [13, 15, "charge"],
    [15, 18, "hold"],
    [18, 24, "normal"],
  ];
  const blocks = [];
  const soc = [];
  let percent = 45;
  for (let day = from; day < from + 48 * HOUR_MS; day += 24 * HOUR_MS) {
    for (const [a, b, state] of hours) {
      const start = day + a * HOUR_MS;
      const end = day + b * HOUR_MS;
      for (let at = start; at < end; at += QUARTER_MS) {
        if (state === "charge") percent = Math.min(95, percent + 3);
        if (state === "normal") percent = Math.max(12, percent - 1.5);
        soc.push([at + QUARTER_MS, percent]);
      }
      if (end > now) blocks.push({ start, end, state });
    }
  }
  return { blocks, soc: soc.filter(([at]) => at > now), reason: "" };
}

// The band under the chart: a segment per state but normal, with its word where there is room
export function planBand(plan, { x, from, to, top, dark, words, clock, defs }) {
  defs.push(
    `<pattern id="battery-hold" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="5" style="stroke:${planColor("hold", dark)};stroke-width:2;stroke-opacity:0.45"></line></pattern>`
  );
  return plan.blocks.flatMap((block) => {
    const start = Math.max(block.start, from);
    const end = Math.min(block.end, to);
    if (block.state === "normal" || start >= end) return [];
    const a = x(start) + 0.5;
    const width = Math.max(x(end) - x(start) - 1, 1);
    const color = planColor(block.state, dark);
    const word = words[block.state];
    const name = `${word} ${clock.format(new Date(block.start))}–${clock.format(new Date(block.end))}`;
    const paint =
      block.state === "hold" ? "fill:url(#battery-hold)" : `fill:${color};fill-opacity:0.3`;
    const text =
      width >= word.length * 5.4 + 6
        ? `<text x="${a + width / 2}" y="${top + BAND_HEIGHT / 2}" text-anchor="middle" dominant-baseline="central" style="fill:var(--primary-text-color);font-size:10px">${word}</text>`
        : "";
    return [
      `<g class="battery-block ${block.state}"><title>${name}</title><rect x="${a}" y="${top}" width="${width}" height="${BAND_HEIGHT}" rx="3" style="${paint};stroke:${color};stroke-width:1"></rect>${text}</g>`,
    ];
  });
}

// The charge expected over the plot's height, 0 % at its bottom
export function socY(percent, top, bottom) {
  return bottom - (Math.min(Math.max(percent, 0), 100) / 100) * (bottom - top);
}

export function socLine(plan, { x, from, to, top, bottom }) {
  const points = plan.soc.filter(([time]) => time >= from && time <= to);
  if (points.length < 2) return "";
  const path = points
    .map(([time, percent], i) => `${i ? "L" : "M"}${x(time)},${socY(percent, top, bottom)}`)
    .join("");
  return `<path class="battery-soc" d="${path}" style="fill:none;stroke:var(--primary-text-color);stroke-opacity:0.55;stroke-width:1.5;stroke-dasharray:1 4;stroke-linecap:round"></path>`;
}

// What the battery does now, until when, why, and what comes next. `when` writes a moment
export function planSentence(plan, strings, when) {
  const [now, next] = plan.blocks;
  return [
    fill(strings.now[now.state], { time: when(now.end) }),
    escapeHtml(plan.reason),
    next && strings.next[next.state],
  ]
    .filter(Boolean)
    .join(" ");
}

export function percentText(language, percent) {
  return percent === undefined ? "" : formatPercent(language, percent / 100);
}
