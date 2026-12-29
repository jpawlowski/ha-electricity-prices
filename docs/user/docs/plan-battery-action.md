# Plan Battery Action

The `plan_battery` action is for a **small battery that covers the consumption of the house**, such as the one of a balcony power plant. It tells how dear each coming quarter hour is and, if you allow it, the one block of charging from the grid that saves most.

It **controls nothing** and **knows no forecast** of your consumption or of the sun: it works from the published prices, one average consumption and the state of charge now. What your battery does at a given moment is up to your automation, for which the [balcony battery blueprint](automation-examples.md#balcony-battery-zero-export) is made.

:::warning Experimental
The `plan_battery` action is **experimental** and has not been tried on a real device. Its parameters and response may change in future releases. Please [report any issues](https://github.com/jpawlowski/ha-electricity-prices/issues).
:::

For larger systems, leave the planning to tools made for it, see [Known limitations](known-limitations.md).

## Inputs

| Field | Default | Description |
|-------|---------|-------------|
| `battery_capacity_kwh` | required | Usable capacity. |
| `average_consumption_w` | required | What the house draws while the battery covers it. |
| `current_soc_percent` | | State of charge now; needed to plan charging. |
| `reserve_soc_percent` | `10` | Never used. Energy below it earns nothing. |
| `allow_grid_charging` | `false` | Plan a charging block. |
| `target_soc_percent` | `100` | Charging stops here; above the reserve. |
| `max_charge_power_w` | | Needed to plan charging. |
| `round_trip_efficiency` | `0.75` | Energy taken out divided by energy put in. |
| `min_advantage_per_kwh` | `0` | What a kWh has to gain, in the price unit of your home. |
| `charge_not_before` | | Earliest start of the block. |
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
| `success` | `false` only when the prices could not be read. |
| `plan_start`, `plan_end` | The running quarter hour and the end of the known prices. |
| `includes_tomorrow` | Whether tomorrow's prices are in the plan. |
| `bands` | One character per quarter hour from `plan_start`, see below. |
| `charging` | `start`, `end`, `duration_minutes`, `energy_kwh` (taken from the grid), `price_mean` and `saving`, or empty. |
| `reason` | Why there is no charging block. |

**Bands:** each character is `0` to `9` or `a` to `z` and sorts as the price of its quarter hour does. A band is as wide as the minimum advantage (wider where 36 bands would not hold all prices), counted from the cheapest price, and one band counts as equally dear. Two prices closer than that can still fall into neighbouring bands: with a cheapest price of 20 ct and 5 ct of advantage, 24 ct and 26 ct do. A `-` marks a quarter hour before the charging block that is too cheap: energy used there would cost more to buy back than it saves. A battery that lasts for _n_ quarter hours is best used in the _n_ highest bands.

## The charging block

Of all blocks of at least 30 minutes that start with a quarter hour not yet begun, it takes the one that saves most, or none:

- The energy in the battery covers the dearest quarter hours first; only what is bought beyond that earns anything.
- Before the block, stored energy is used where the price is above what buying it back costs. The block is sized for the state of charge that leaves.
- Every quarter hour counts at its own price, the last one only as far as it is needed.
- There is meant to be one block a day: should the best one be tomorrow's and one of today pays already for the hours until then, today's is returned. Plan again once it is over.
- Losses are those of the round trip. Each kWh a block adds has to gain the minimum advantage for the block to be chosen; `saving` is the money saved, without taking the advantage off.
- Of the running quarter hour only what is left of it counts.

## Reason codes

| Code | Meaning |
|------|---------|
| `price_data_unavailable` | The prices could not be read; `success` is `false`. |
| `no_data_in_range` | No prices are published for now. |
| `charging_not_allowed` | `allow_grid_charging` is off, or no state of charge was given. |
| `battery_full` | Less than 30 minutes of charging fit into the battery. |
| `no_time_left` | Less than 30 minutes of prices are left, from `charge_not_before` on where you give it. |
| `not_worth_it` | No block saves anything after losses and the minimum advantage. |
