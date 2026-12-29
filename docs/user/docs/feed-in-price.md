---
sidebar_label: ☀️ Feed-In Price
---

# Feed-in price

If you feed electricity into the grid, for example from solar panels, a kilowatt hour has two prices: what you pay for one from the grid, and what you get for one you feed in. With both, automations can decide whether to use, store or feed in your energy.

Open the settings at **Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **☀️ Feed-In Price**, and turn on **I feed electricity into the grid**. The entities appear right after, and disappear when you turn it off.

## Feeding in without payment

If you get nothing for what you feed in, as is common with a balcony power plant, there is no feed-in price to enter and you can leave it turned off. The integration does not put an amount on energy given away. Every kilowatt hour you use at home instead saves the price you would pay for it.

## What you get

The feed-in price starts from the exchange price. A **fixed payment** takes its place. Add entries for everything else, in the same way as for the [price components](price-components.md), also limited to times, days or dates.

| Type | Counts as |
|------|-----------|
| **Fixed payment** | Takes the place of the exchange price |
| **Percentage on the exchange price** | Added to it; enter `-10` if you get 90 % |
| **Bonus** | Raises the price |
| **Deduction by the supplier**, **Feed-in grid fee**, **Other deduction** | Lower the price. Enter positive amounts |
| **Percentage on other entries** | Percent of a [subtotal](price-components.md#percentages-on-a-subtotal). It has the sign of what it refers to: 10 % of a deduction is another deduction, while a share taken from the whole price is negative, such as `-7` |
| **VAT paid to you** | Percent on everything marked for it. Leave it out if you get the price without VAT |

| Switch | Effect |
|--------|--------|
| **My contract pays by the hour** | The average exchange price of each clock hour counts instead of the price of each quarter hour |
| **No payment while the exchange price is negative** | The price is zero then, also with a fixed payment |
| **I never pay for feeding in** | The price does not fall below zero |

[Octopus Energy Germany](octopus-germany.md) does not tell the exchange price. There, you need a fixed payment.

### Examples

- **Netherlands, dynamic contract from 2027:** no entries if your supplier pays the bare exchange price. Some add VAT or a bonus.
- **Germany, fixed payment under the EEG:** **Fixed payment** with your rate and **Add VAT** off. Newer systems get nothing while the exchange price is negative (§ 51 EEG). Whether that applies to yours depends on when it was built, on its size and on its smart meter; ask your grid operator. If it does, turn on **No payment while the exchange price is negative**.

## Entities

| Entity | Shows |
|--------|-------|
| **Feed-In Price**, **Next Feed-In Price** | The price in this and the next quarter hour. Below zero, you pay for feeding in |
| **Lowest**, **highest** and **average** feed-in price | For today and tomorrow. The average is over all hours, not only those with sun |
| **Price Difference to Feed-In** | What a kilowatt hour from the grid costs more than a fed-in one brings, right now |
| **Feed-In Price (Energy Dashboard)** | The feed-in price in the base currency, off by default |
| **Feed-In Costs Money** (binary sensor) | On while the feed-in price is below zero |
| **Consumption Earns Money** (binary sensor) | On while the price you pay is below zero |

There are no price levels, ratings and best price periods for feeding in. They compare a price with its average, and an average close to zero makes that meaningless.

**Energy dashboard:** select **Feed-In Price (Energy Dashboard)** as the entity with the current price of your return to the grid. If your prices are shown in the base currency anyway, use **Feed-In Price**.

## Finding times

The actions `find_cheapest_block`, `find_cheapest_hours`, `find_most_expensive_block` and `find_most_expensive_hours` have the option **Price**. With **What I get for feeding in**, the most expensive hours are the best ones to feed in stored energy:

```yaml
action: electricity_prices.find_most_expensive_block
data:
  duration:
    hours: 2
  search_scope: next_24h
  price_type: feed_in
response_variable: discharge
```

`get_price` returns the feed-in price of an interval as `feed_in`, and `get_chartdata` delivers it with `price_source: feed_in`, though not together with `period_filter`: best and peak price periods are those of the price you pay. The field is missing where nothing says what you get, for example outside of the times of a fixed payment if your source does not tell the exchange price.

## Example: use, store or feed in

```yaml
automation:
  - alias: "Charge the battery instead of paying for feeding in"
    triggers:
      - trigger: state
        entity_id: binary_sensor.<home_name>_feed_in_costs_money
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.battery_charging
```

## Limitations

- The integration does not know how much you feed in, so monthly or yearly limits of a payment are not covered.
- Net metering, where a fed-in kilowatt hour cancels one you use, needs no feed-in price: both are worth the same.
