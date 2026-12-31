# Actions Overview

Electricity Prices provides **actions** (formerly called "services") that you can use in automations, scripts, and dashboards. Home Assistant surfaces them in **Settings** > **Tools** > **Actions** and in the automation/script editor.

Behind the scenes, YAML still uses the `service:` key — but the UI calls them "actions".

## Choosing the Home

**If you only have one home, you can leave this out** — the action uses it. With several homes, an action needs to know which one you mean: pass the device of the home as `device_id`. Without it, the action stops with an error, even while one of them is not loaded.

### In the action UI — no lookup needed

In **Settings** > **Tools** > **Actions** and in the automation and script editor, the field **Home or time-travel view** is a device picker. Select your home, and Home Assistant fills in the ID.

### In YAML — let Home Assistant fill it in

The quickest way to the ID is to select the home in the action UI and then switch to YAML mode: the `device_id` line is what you need. Put it wherever you see `YOUR_DEVICE_ID` in the YAML examples.

In automations and scripts you can also look it up from any entity of the home, without copying an ID:

```yaml
data:
    device_id: "{{ device_id('sensor.<home_name>_current_electricity_price') }}"
```

:::info One action works with the account
`refresh_user_data` refreshes one entry, such as an account, with all its homes. It takes the entry as `entry_id`, and only needs it if you have more than one.
:::

## Asking a Time-Travel View Instead

The same `device_id` field also takes the device of a [time-travel view](time-travel.md). The action then answers as that view — on the view's clock, from the view's cached prices — instead of live.

This is what lets you rehearse an automation against a day whose prices you already know: point the same action at a `-7 days` view and `next_24h` means last week's next 24 hours. See [Using a view from an action](time-travel.md#using-a-view-from-an-action) for details.

## Planning before tomorrow's prices are known

Actions that search a range say [how far the prices are known](scheduling-actions.md#how-far-the-prices-are-known), so an automation can tell the best of what is known from the best there is.

## All Actions at a Glance

### Scheduling Actions

:::warning Experimental
`plan_charging` and `plan_battery` are **experimental** and still undergoing testing. Their parameters and response format may change in future releases. Use them with care and [report issues](https://github.com/jpawlowski/ha-electricity-prices/issues).
:::

Find the cheapest (or most expensive) time windows for your appliances. Ideal for automating when to run devices based on your prices.

| Action | Description | Best For |
|--------|-------------|----------|
| [`find_cheapest_block`](scheduling-actions.md#find-cheapest-block) | Cheapest contiguous window | Dishwasher, washing machine, dryer |
| [`find_cheapest_hours`](scheduling-actions.md#find-cheapest-hours) | Cheapest N hours (non-contiguous OK) | EV charging, battery storage, pool pump |
| [`find_cheapest_schedule`](scheduling-actions.md#find-cheapest-schedule) | Multiple appliances, no overlap | Dishwasher + washing machine overnight |
| [`find_most_expensive_block`](scheduling-actions.md#find-most-expensive-block) | Most expensive contiguous window | Peak avoidance, battery discharge |
| [`find_most_expensive_hours`](scheduling-actions.md#find-most-expensive-hours) | Most expensive N hours | Demand response, consumption shifting |
| [`plan_charging`](plan-charging-action.md) | Battery/EV schedule from SoC + power | Home battery, EV, deadline-aware charging |
| [`plan_battery`](plan-battery-action.md) | What a battery should do over the known prices | Home or balcony battery |
| [`find_wind_and_sun_block`](wind-and-sun.md#find-the-best-time) | The stretch with the most wind and sun, not by price | A fixed price, in Germany and Austria |

With solar panels, `find_cheapest_block` and `find_cheapest_hours` can also [count your own sun](scheduling-actions.md#count-your-own-sun).

**→ [Scheduling Actions — Full Guide](scheduling-actions.md)** with parameters, response formats, decision flowchart, and automation examples.
**→ [Plan Charging Action — Guide](plan-charging-action.md)** for battery/EV charging scheduled from SoC and power (not duration).

### Automation memory

`get_automation_memory` and `change_automation_memory` keep a few values of an automation from one run to the next, across restarts. The [appliance and EV charging blueprints](automation-examples.md#appliance-blueprints-dishwasher-washing-machine-dryer) and the [battery blueprint](automation-examples.md#home-and-balcony-battery-follow-the-recommendation) use them, so that they need no helpers.

| Field | Description |
|-------|-------------|
| `automation` | The automation the values belong to, usually `"{{ this.entity_id }}"`. |
| `set` | Fields to set; `null` removes one. |
| `add` | Numbers to add to fields. |
| `expect` | Change only if these fields hold these values (`null`: not there). |

Both answer with `values` and `revision`, `change_automation_memory` also with `changed`. `get_automation_memory` also answers with `empty_inputs`: the blueprint inputs of the automation that hold an empty list, such as actions that were added and removed again. An automation can keep 32 fields and 4 KiB of numbers, texts, true or false and lists of these. A field whose name starts with `wake_` holds a Unix time in seconds, and anything else is refused there: once it has passed, the event `electricity_prices_automation_wake` with `automation` and `name` is fired, and every five minutes again until you remove the field or set it later. The values stay when you rename the automation and are removed with it. Anything that can call actions can read and change the values of any automation, so do not keep secrets there.

### Appliance Actions

What your household appliances use per run, remembered per program.

| Action | Description |
|--------|-------------|
| [`record_appliance_run`](appliance-runs-actions.md#record-a-run) | Remember energy and duration of a finished run |
| [`get_appliance_estimate`](appliance-runs-actions.md#ask-what-to-expect) | What to expect of the next run |
| [`forget_appliance_runs`](appliance-runs-actions.md#forget) | Forget an appliance or one of its programs |

### Chart & Visualization Actions

Generate chart-ready data for your dashboards, and example configurations for ApexCharts Card.

| Action | Description |
|--------|-------------|
| [`get_chartdata`](chart-actions.md#electricity_pricesget_chartdata) | Price data in chart-friendly formats (arrays, filtering, rolling windows) |
| [`get_apexcharts_yaml`](chart-actions.md#electricity_pricesget_apexcharts_yaml) | Auto-generated ApexCharts card configuration with color-coded price levels |
| [`get_dashboard_yaml`](dashboard-examples.md#complete-dashboard-as-a-starting-point) | A complete dashboard view (verdict, charts, course of the day) to paste into your dashboard |

**→ [Chart & Visualization Actions — Full Guide](chart-actions.md)** with parameters, examples, rolling window modes, and how to switch from the export sensor.

### Data & Utility Actions

Fetch raw price data or refresh cached information.

| Action | Description |
|--------|-------------|
| [`get_price`](data-actions.md#electricity_pricesget_price) | Fetch raw price intervals for any time range (with intelligent caching) |
| [`refresh_user_data`](data-actions.md#electricity_pricesrefresh_user_data) | Read homes and contracts from the price source again |

**→ [Data & Utility Actions — Full Guide](data-actions.md)** with parameters and response formats.
