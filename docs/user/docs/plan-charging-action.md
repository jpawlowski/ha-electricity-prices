# Plan Charging Action

The `plan_charging` action turns **battery parameters** into a complete **cost-minimized charging schedule**. Instead of manually computing energy, duration, and power, you describe the battery (capacity, current SoC, target SoC, max power) and the action returns a per-interval plan with SoC progression, cost totals, and segment grouping.

:::warning Experimental
The `plan_charging` action is **experimental** and still undergoing testing. Its parameters, response format, and behavior may change in future releases. Use it in automations with care, and please [report any issues](https://github.com/jpawlowski/ha-electricity-prices/issues).
:::

:::tip When to use this
If you already know the duration in minutes and just need the cheapest time window, use [`find_cheapest_hours`](scheduling-actions.md#find-cheapest-hours) or [`find_cheapest_block`](scheduling-actions.md#find-cheapest-block). Use `plan_charging` when you know your battery/EV parameters and want the integration to compute the duration, account for charging losses, and produce a SoC progression.
:::

## At a Glance

| Situation | Example |
|-----------|---------|
| Home battery: "Charge from 20% to 80%, 80 % round trip" | `current_soc_percent: 20`, `target_soc_percent: 80`, `battery_capacity_kwh: 10`, `round_trip_efficiency: 0.8` |
| EV with 3-phase charger: "Use 1/2/3 phases as needed" | `charge_power_steps_w: [1380, 4140, 11000]`, `charging_efficiency: 0.93` |
| Battery with modulation: "30 W – 1200 W continuous" | `min_charge_power_w: 30`, `max_charge_power_w: 1200` |
| Deadline-aware: "At least 50% before next peak" | `must_reach_soc_percent: 50`, `must_reach_by_event: next_peak_period` |
| Arbitrage: "Only charge if later discharge is profitable" | `expected_discharge_price: 28` (ct/kWh), `reserve_for_discharge: true` |

## Required Inputs

| Field | Description |
|-------|-------------|
| `max_charge_power_w` | Maximum charging power in watts (upper bound for every interval). |
| `current_soc_percent` **or** `current_soc_kwh` | Current battery state of charge. |
| `target_soc_percent` **or** `target_soc_kwh` | Desired battery state of charge. |
| `battery_capacity_kwh` | Required when you use percent values. |

All other inputs (deadline, power steps, grid limit, economics, search range) are optional.

## Choosing Between Fixed / Continuous / Stepped Power

| Mode | Trigger | Behavior |
|------|---------|----------|
| **Fixed** | Only `max_charge_power_w` set | Every selected interval charges at full power. Last interval may over-shoot the target slightly (rounding up). |
| **Continuous** | Add `min_charge_power_w` | Planner can reduce the final partial interval down to the minimum power — no over-shoot. |
| **Stepped** | Add `charge_power_steps_w: [a, b, c]` | Planner picks the smallest allowed step that covers the remaining energy. Mutually exclusive with `min_charge_power_w`. |

## Which prices decide

The plan takes the cheapest quarter hours at their real prices. With `smooth_outliers: true`, a single price spike or dip is judged by the prices around it instead, so the plan can then leave out a very cheap or even negative quarter hour and cost more. It is off by default, as in every search action: see [Outlier smoothing](scheduling-actions.md#outlier-smoothing).

## Losses

Not all energy drawn from the grid ends up in the battery, and not all of it comes out again. Give the losses in one of two ways:

- `round_trip_efficiency` — energy taken out divided by energy put in, charging and discharging together (0.4 to 1), as in [`plan_battery`](plan-battery-action.md). Each direction loses the same share: its efficiency is the square root.
- `charging_efficiency` and `discharging_efficiency` — each direction on its own (0.5 to 1). They cannot be combined with `round_trip_efficiency`.

**Without any of them, 0.75 is assumed for both together**, so about 0.87 for each direction; a direction you leave out has that value too. To store 1 kWh the plan then draws about 1.15 kWh from the grid, so about 13 % of what is drawn is lost while charging. Another 13 % of the stored energy is lost when it is used: 0.87 kWh come out, three quarters of what was drawn. Only the charging loss changes how much the plan buys; the discharging loss counts in the [economics](#economics-arbitrage).

`current_soc_*` and `target_soc_*` are energy in the battery, `max_charge_power_w` and `total_energy_kwh` are what is drawn from the grid.

### Electric cars

For a car, set `charging_efficiency`. Nothing is discharged for your house, so only the loss while charging counts, and the value for a home battery would buy too much. [Measurements of the ADAC](https://www.adac.de/rund-ums-fahrzeug/elektromobilitaet/laden/ladeverluste-elektroauto-studie/) (German motoring club, August 2026, five cars) found:

| Charged at | Lost | `charging_efficiency` |
|------------|------|-----------------------|
| Wallbox with 11 or 22 kW | 5 to 7 % | `0.93` |
| Household socket with 2.3 kW | 13 to 15 % (one car 24 %) | `0.85` |

Your car can differ: compare what your meter counts for a charge with what the car says it took in.

## Charging over several days

A car that is not needed before Sunday can wait for the cheapest night until then. With the [price forecast](price-forecast.md) of the home on, `include_forecast: true` adds predicted prices after the published ones. Set how far to look with `search_end` or `must_finish_by`. A [deadline](#deadlines) given with `must_reach_by` also takes the search with it; without any of them the search still ends tomorrow.

```yaml
service: electricity_prices.plan_charging
data:
  current_soc_percent: 20
  target_soc_percent: 80
  battery_capacity_kwh: 60
  max_charge_power_w: 11000
  charging_efficiency: 0.93
  search_end: "2027-01-03 08:00:00"
  include_forecast: true
response_variable: plan
```

Each interval says `forecast: true` or `false`, and `based_on_forecast` says it for the schedule. A prediction is often off, so plan again as prices are published, and do not let a plan that rests on a forecast keep you from a deadline. Predicted prices have no level or rating, so `include_forecast` cannot be combined with `max_price_level` or `min_price_level`. `prices_known_until` and `search_range_covered` keep counting published prices only.

## Deadlines

Combine a **minimum SoC** with a **deadline**:

- `must_reach_soc_percent` / `must_reach_soc_kwh` — the minimum you need by the deadline.
- Then pick one of:
  - `must_reach_by` — absolute datetime.
  - `must_reach_by_event` — one of `midnight`, `next_peak_period`, `next_best_period_end`.

The planner runs a two-pass schedule: first guarantee the minimum SoC before the deadline using the cheapest pre-deadline intervals, then fill the remaining target with the cheapest intervals from the full search range.

## Economics (Arbitrage)

For "charge cheap now, discharge expensive later" use cases:

- The [efficiencies](#losses) decide what is left of a kWh.
- `expected_discharge_price` — expected price per kWh at discharge time (in your configured display unit).
- `reserve_for_discharge` — when `true`, discards intervals that are unprofitable given the round-trip efficiency.
- `min_advantage_per_kwh` — what a kWh has to gain between being charged and being used, after the losses, in the price unit of your home (default `0`), so that the battery is not worn for a tiny gain. It is the same value as in [`plan_battery`](plan-battery-action.md). It needs `expected_discharge_price`: a kWh is charged only where `expected_discharge_price - price / round-trip efficiency` is at least this much, also without `reserve_for_discharge`.
- `max_cost_per_kwh` — a hard ceiling; any interval above this price is discarded before scheduling.

The response's `economics.break_even_price` tells you the maximum charging price at which the round-trip still breaks even.

## Examples

### Home battery — charge from 20% to 80% overnight

<details>
<summary>Show YAML</summary>

```yaml
service: electricity_prices.plan_charging
data:
  battery_capacity_kwh: 10
  current_soc_percent: 20
  target_soc_percent: 80
  round_trip_efficiency: 0.8
  max_charge_power_w: 2500
  search_scope: remaining_today
response_variable: plan
```

</details>

### EV — 3-phase, at least 50% before next peak period

<details>
<summary>Show YAML</summary>

```yaml
service: electricity_prices.plan_charging
data:
  battery_capacity_kwh: 60
  current_soc_percent: 30
  target_soc_percent: 80
  must_reach_soc_percent: 50
  must_reach_by_event: next_peak_period
  charging_efficiency: 0.93
  max_charge_power_w: 11000
  charge_power_steps_w: [1380, 4140, 11000]
  grid_import_limit_w: 16000
response_variable: plan
```

</details>

### Battery arbitrage — only if profitable

<details>
<summary>Show YAML</summary>

```yaml
service: electricity_prices.plan_charging
data:
  battery_capacity_kwh: 10
  current_soc_percent: 10
  target_soc_percent: 100
  charging_efficiency: 0.92
  discharging_efficiency: 0.92
  expected_discharge_price: 28   # ct/kWh expected when discharging, in the price unit of your home
  reserve_for_discharge: true
  min_advantage_per_kwh: 5
  max_charge_power_w: 3000
  search_scope: next_48h
response_variable: plan
```

</details>

## Response Structure

The response contains the following top-level keys:

| Key | Description |
|-----|-------------|
| `success` | `true` when the request itself worked (even if no schedule was produced); `false` only on an outage of the price source (`reason: "price_data_unavailable"`). |
| `intervals_found` | `true` when a schedule was produced. |
| `battery` | Normalized SoC / capacity / efficiency / `achieved_soc_kwh` (what you actually reach with the returned schedule). |
| `charging` | Mode, total duration, total energy, total cost, and the `schedule` block. |
| `charging.schedule` | `segments[]`, `intervals[]`, `segment_count`, `seconds_until_start`, `seconds_until_end`, and price statistics. |
| `deadline` | Present when a deadline was set — includes `must_reach_by`, `must_reach_soc_kwh`, `achieved_soc_kwh`, `deadline_met`. |
| `economics` | Present when any economic parameter was set — includes `break_even_price`, `expected_net_savings`, `round_trip_efficiency`. |
| `price_comparison` | Difference between the selected schedule and the most expensive equivalent window. |
| `relaxation_applied` / `relaxation_steps` | Whether the schedule was relaxed to fit available data. |
| `reason` | Stable reason code when no schedule was found (see below). |
| `based_on_forecast` / `attribution` | With `include_forecast`: whether the schedule contains predicted prices, and who predicts them. |

### Per-Interval Fields

Each entry in `charging.schedule.intervals[]` includes:

- `starts_at`, `ends_at`, `price`, `level`, `rating_level`
- `power_w` — power assigned to this interval (watts)
- `grid_energy_kwh` — energy drawn from the grid
- `stored_energy_kwh` — energy actually stored after losses
- `soc_after_kwh`, `soc_after_percent` — cumulative SoC after this interval
- `forecast` — with `include_forecast`: whether the price of this interval is predicted

## Before tomorrow's prices are published

The response carries `prices_known_until`, `search_range_covered` and `latest_start`, as described under [How far the prices are known](scheduling-actions.md#how-far-the-prices-are-known). `latest_start` is the last start from which the amount you asked for still fits at full power before `must_finish_by` and `must_reach_by`. It stays the same when the plan is shortened or cannot be made. With `must_reach_by` alone, `search_range_covered` says whether the prices reach that moment.

## Reason Codes

When no schedule is found, `reason` contains one of:

| Code | Meaning |
|------|---------|
| `price_data_unavailable` | The price source was temporarily unavailable for an uncached range. This is the **only** case where `success` is `false` — treat it as a transient error and retry later. Your sensors keep running from cache. |
| `already_at_target` | Current SoC is already at or above target — no charging needed. |
| `no_data_in_range` | The search range has no price data. Often **not an error**: tomorrow's prices are usually published around 13:00 Central European Time, but the day-ahead auction can be delayed — sometimes the data only arrives later in the afternoon or evening. A range covering tomorrow returns this until then (with `success: true`). Retry later. |
| `no_intervals_matching_level_filter` | `min_price_level` / `max_price_level` filtered everything out. |
| `no_intervals_after_economic_filter` | `max_cost_per_kwh` or `reserve_for_discharge` filtered everything out. |
| `energy_unreachable` | The energy needed cannot be charged within the available intervals + power limits. |
| `energy_unreachable_by_deadline` | The minimum SoC cannot be reached before the deadline with the available intervals. |
| `selection_above_distance_threshold` | `min_distance_from_avg` is not satisfied by the cheapest selection. |

## Related

- [`find_cheapest_hours`](scheduling-actions.md#find-cheapest-hours) — when you already know the duration in minutes.
- [`find_cheapest_block`](scheduling-actions.md#find-cheapest-block) — for appliances that must run uninterrupted.
- [Scheduling Actions](scheduling-actions.md) — shared parameters (search range, price filters, relaxation).
