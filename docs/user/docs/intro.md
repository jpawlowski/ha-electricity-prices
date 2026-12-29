---
comments: false
---

# User Documentation

**Electricity Prices & Planning** is an integration for Home Assistant. It reads your quarter-hourly electricity prices and helps you run the dishwasher, charge the car or heat water when electricity is cheap.

It works with:

- **[Tibber](tibber.md)** contracts
- **[Octopus Energy Germany](octopus-germany.md)** contracts, with a fixed, time-of-use or dynamic tariff
- other contracts that follow the electricity exchange, through **[exchange prices](exchange-prices.md)** plus your own fees

:::info Not affiliated with any supplier or service
This is an independent, community-maintained integration. No supplier or service it uses makes or endorses it.
:::

## Where to start

1. **[Choose a price source](choose-a-source.md)** and see what you need for it
2. **[Install](installation.md)** the integration from the Marketplace and add it
3. **[Configure](configuration.md)** what you like; all settings have defaults

## What you can do

| You want to | Read |
|---|---|
| See what the price is and what tomorrow brings | [Dashboard cards](dashboard-cards.md), [dashboard examples](dashboard-examples.md) |
| React to cheap and expensive times | [Price periods](period-calculation.md), [automation examples](automation-examples.md) |
| Find the best time for a job of a given length | [Scheduling actions](scheduling-actions.md) |
| Add grid fee, taxes and margin | [Price components](price-components.md) |
| Feed solar power into the grid | [Feed-in price](feed-in-price.md) |
| Use a small battery | [Plan battery action](plan-battery-action.md), [plan charging action](plan-charging-action.md) |
| Use electricity when there is plenty of it, with a fixed tariff | [Fixed tariff](fixed-tariff.md) |
| Look beyond tomorrow | [Price forecast](price-forecast.md) |
| Test an automation against past days | [Time-travel views](time-travel.md) |
| Look up an entity | [Entity reference](sensor-reference.md), [sensors](sensors-overview.md) |

## Need help?

See the [FAQ](faq.md), [troubleshooting](troubleshooting.md) and [known limitations](known-limitations.md). Then search the [issues](https://github.com/jpawlowski/ha-electricity-prices/issues) or open a [new one](https://github.com/jpawlowski/ha-electricity-prices/issues/new).

These pages are for users. To work on the integration, see the [developer documentation](https://github.com/jpawlowski/ha-electricity-prices/tree/main/docs/development).
