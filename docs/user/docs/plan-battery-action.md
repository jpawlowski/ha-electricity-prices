# Plan Battery Action

The `plan_battery` action plans a battery over the known prices. With the device of a [battery](battery.md) it returns the plan that its sensors show. Without one, you give the values here.

It **controls nothing**. With values given, it **knows no forecast** of your consumption or of the sun: it works from the published prices, one average consumption and the state of charge now. To act on a plan, add a battery and use the [battery blueprint](automation-examples.md#home-and-balcony-battery-follow-the-recommendation).

:::warning Experimental
The `plan_battery` action is **experimental** and has not been tried on a real device. Its parameters and response may change in future releases. Please [report any issues](https://github.com/jpawlowski/ha-electricity-prices/issues).
:::

For larger systems, leave the planning to tools made for it, see [Known limitations](known-limitations.md).

## The plan of a battery

```yaml
action: electricity_prices.plan_battery
data:
  device_id: 1a2b3c4d5e6f
response_variable: plan
```

Pick the device of the battery. Give no other value but `use_base_unit`: the settings of the battery count. The response has `success`, `home_id`, `currency`, `price_unit`, `plan`, `soc_forecast`, `updated_at` and `inputs`, as the [attributes of the recommendation](battery.md#attributes-of-the-recommendation).

## Inputs without a battery

| Field | Default | Description |
|-------|---------|-------------|
| `battery_capacity_kwh` | required | Usable capacity. |
| `current_soc_percent` | required | State of charge now. |
| `average_consumption_w` | required | What the house draws while the battery covers it. |
| `max_charge_power_w` | required | What the battery takes from the grid; one of the two powers is enough. |
| `max_discharge_power_w` | as charging | The most the battery delivers. |
| `reserve_soc_percent` | `10` | Never used. |
| `allow_grid_charging` | `false` | Plan charging from the grid. |
| `target_soc_percent` | `100` | Charging from the grid stops here; above the reserve. |
| `allow_feed_in` | `false` | Plan feeding in; only with a feed-in price for the home. Your contract and grid operator have to allow it. |
| `round_trip_efficiency` | `0.75` | Energy taken out divided by energy put in. |
| `min_advantage_per_kwh` | `0` | What a kWh has to gain, in the price unit of your home. |
| `use_base_unit` | `false` | Amounts in EUR/NOK instead of ct/øre. |

The home is chosen with `device_id` as in the [other actions](actions.md). Numbers can also be entities.

```yaml
action: electricity_prices.plan_battery
data:
  battery_capacity_kwh: 2
  current_soc_percent: sensor.battery_soc
  average_consumption_w: 200
  allow_grid_charging: true
  max_charge_power_w: 800
  target_soc_percent: 80
  min_advantage_per_kwh: 5
response_variable: plan
```

## Response

| Key | Description |
|-----|-------------|
| `success` | `false` when the prices could not be read, or a battery has no plan. |
| `home_id`, `currency`, `price_unit` | Which home, and the unit of the prices. |
| `plan`, `soc_forecast`, `updated_at`, `inputs` | As the [attributes of the recommendation](battery.md#attributes-of-the-recommendation). |

Without a battery device, the response also carries `prices_known_until` and `search_range_covered`, as [the other actions](scheduling-actions.md#how-far-the-prices-are-known) do: `true` once the prices reach the end of tomorrow. `latest_start` is always `null`, since the plan has no deadline.
