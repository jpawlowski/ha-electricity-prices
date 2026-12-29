---
sidebar_label: 🔀 Coming from octopus_germany
---

# Coming from the `octopus_germany` integration

Customers of Octopus Energy in Germany may already use [`octopus_germany`](https://github.com/thecem/octopus_germany). This page shows how the two relate. It is based on the public README and code of that project, read on 2026-12-29 (version 0.0.213). Some of its files were not read, and it may have changed since.

:::info
The integrations are independent projects. Neither is made or endorsed by Octopus Energy.
:::

## In short

`octopus_germany` covers your **Octopus account**: prices, balances, meter readings, gas, and control of Intelligent Octopus. This integration covers **prices and planning**: when electricity is cheap, and what to run then. If you want both, running both is a reasonable choice.

## What this integration does not have

`octopus_germany` offers these, and you keep it for them:

- Account balances (electricity, gas, heat)
- Meter readings and exports of smart meter data, and cost reports
- Submitting meter readings
- Gas: price, tariff, meter and contract
- Intelligent Octopus: smart control and boost charge switches, charging preferences, planned dispatches and vehicle values
- Sensors for the grid fee on its own and for the § 14a module
- Standing charge as an attribute

## What you get here in addition

The files we read showed no counterpart for these:

- [Best and peak price periods](period-calculation.md) as binary sensors, with start, end and countdown
- [Price levels and ratings](sensors-ratings-levels.md), [trends](sensors-trends.md) and [volatility](sensors-volatility.md)
- Lowest, highest and average prices for [today and tomorrow](sensors-overview.md)
- [Actions](scheduling-actions.md) that find the cheapest time for one or several appliances, and [charging plans](plan-charging-action.md)
- [Dashboard cards](dashboard-cards.md) and [blueprints](automation-examples.md)
- A [feed-in price](feed-in-price.md) that you enter
- [Time-travel views](time-travel.md) (not with a dynamic tariff, which has no past prices)

## Which sensor corresponds to which

Note the unit: `octopus_germany` states its price sensors in **€/kWh**. This integration shows **ct/kWh** by default for euro prices. Check the thresholds in your automations.

| `octopus_germany` | Here |
|---|---|
| **Electricity Price** | **Current Electricity Price** (`current_interval_price`) in ct/kWh, or **Current Electricity Price (Energy Dashboard)** (`current_interval_price_base`) in €/kWh |
| **Electricity Price with Variable Grid Fee** | **Current Electricity Price**. The grid fee by time of day is included when Octopus reports module 3 |
| **Variable Grid Fee** | No sensor for the grid fee alone |
| **Section 14a Module** | None |
| Price lists in the attributes of **Electricity Price** | The [`get_price`](data-actions.md#electricity_pricesget_price) and [`get_chartdata`](chart-actions.md) actions |
| **Gas Price**, balances, meter readings, Intelligent entities | None |

## What is tested here

| Tariff | Tried with a real Octopus account |
|---|---|
| Fixed | Yes: sign-in, setup and price |
| Time of use, such as Go or Heat | No |
| Dynamic | No |

Please compare the prices with your contract and [report](https://github.com/jpawlowski/ha-electricity-prices/issues) what does not match.

## Running both

Each integration signs in with your Octopus login and asks Octopus on its own. Running them side by side has not been tested.

To switch over completely, set up this integration, point your dashboards and automations at its entities, and then remove `octopus_germany`.
