---
sidebar_label: ☀️ Feed-In Price
---

# Feed-in price

If you feed electricity into the grid, for example from solar panels, a kilowatt hour has two prices: what you pay for one from the grid, and what you get for one you feed in. With both, automations can decide whether to use, store or feed in your energy.

Open the settings at **Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **☀️ Feed-In Price**, and turn on **I feed electricity into the grid**. The entities appear right after, and disappear when you turn it off.

## Feeding in without payment

If you get nothing for what you feed in, as is common with a balcony power plant, there is no feed-in price to enter and you can leave it turned off. The integration does not put an amount on energy given away. Every kilowatt hour you use at home instead saves the price you would pay for it. The scheduling actions can [count your own sun](scheduling-actions.md#count-your-own-sun) that way.

## What you get

The feed-in price starts from the exchange price. A **fixed payment** takes its place, and with a source that does not tell the exchange price, such as [Octopus Energy Germany](octopus-germany.md), you need one. Add entries for everything else, in the same way as for the [price components](price-components.md), also limited to times, days or dates. Amounts are in the main unit of your currency: a payment of 7.78 ct is `0.0778`, see [Amounts are in euro or kroner, not in cents](price-components.md#amounts-are-in-euro-or-kroner-not-in-cents).

If your [Energy dashboard](https://www.home-assistant.io/docs/energy/) counts a fixed amount for the return to the grid, the page already contains it as a fixed payment the first time you open it. Compare it with your contract.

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

- **Netherlands, dynamic contract from 2027:** no entries if your supplier pays the bare exchange price, without energy tax and VAT. If yours adds VAT, a bonus or a fee, add an entry for it.
- **Netherlands, net metering (salderen) until the end of 2026:** a fed-in kilowatt hour is worth what you pay for one. Add a **Bonus** with your energy tax and supplier margin per kWh, net, and **VAT paid to you** with 21 %, both with the **last day** December 31, 2026. From January 1 on, the bare exchange price counts by itself.
- **Germany, fixed payment under the EEG:** **Fixed payment** with your rate and **Amount is net** off. Newer systems get nothing while the exchange price is negative (§ 51 EEG). Whether that applies to yours depends on when it was built, on its size and on its smart meter; ask your grid operator. If it does, turn on **No payment while the exchange price is negative**.

## Entities

| Entity | Shows |
|--------|-------|
| **Feed-In Price**, **Next Feed-In Price** | The price in this and the next quarter hour. Below zero, you pay for feeding in |
| **Lowest**, **highest** and **average** feed-in price | For today and tomorrow. The average is over all hours, not only those with sun |
| **Price Difference to Feed-In** | What a kilowatt hour from the grid costs more than a fed-in one brings, right now |
| **Feed-In Price (Energy Dashboard)** | The feed-in price in the base currency, off by default |
| **Best Feed-In Period** (binary sensor) | On during the [best times to feed in](#best-times-to-feed-in) |
| **Best Feed-In Start** | When the next best time starts, after the running one |
| **Best Feed-In End**, **Remaining Time** | When the current or next best time ends, and how much of the current one is left |
| **Feed-In Costs Money** (binary sensor) | On while the feed-in price is below zero |
| **Consumption Earns Money** (binary sensor) | On while the price you pay is below zero |

There are no price levels and ratings for feeding in. They compare a price with its average, and an average close to zero makes that meaningless.

**Energy dashboard:** select **Feed-In Price (Energy Dashboard)** as the entity with the current price of your return to the grid. If your prices are shown in the base currency anyway, use **Feed-In Price**.

## Best times to feed in

If you have a battery, **Best Feed-In Period** tells you when to empty it into the grid. It does not use percentages of an average, only differences between prices, so it works with prices around and below zero. It works out each day on its own:

1. **Does the day have a best time at all?** Its highest price must be above zero, and at least about one euro cent above its lowest price (0.01 in EUR, CHF and other currencies not listed; 0.1 in DKK, NOK and SEK; 0.04 PLN, 0.05 RON, 0.25 CZK, 4 HUF).
2. **Which quarter hours are good?** Those within the top share of the gap between the lowest and highest price. With the share at 20 %, a day from 2 ct to 12 ct counts every quarter hour of 10 ct or more. Quarter hours of zero or less never count.
3. **Join them.** Good quarter hours that follow each other are one period, also across midnight.
4. **Keep periods long enough.** A period shorter than the minimum grows by the more valuable quarter hour next to it until it is long enough, even if that one is below the share. It can only take quarter hours above zero of days that have a best time; if it cannot grow far enough, it is left out.

Two settings on the **☀️ Feed-In Price** page:

| Setting | Default | Effect |
|---------|---------|--------|
| **Shortest time to feed in** | 60 minutes | Shorter periods are extended |
| **How close to the highest price** | 20 % | Smaller is more selective, larger gives longer periods |

While there is no period today, the attribute `no_period_reason` of the binary sensor says why:

| Value | Meaning |
|-------|---------|
| `spread_too_small` | The price hardly changes over the day. A fixed payment has no best time |
| `not_above_zero` | Feeding in brings nothing at any time |
| `no_feed_in_price` | Nothing says what you get today |
| `too_short` | The good quarter hours cannot be extended to the minimum length |

Without a reason, the prices of today are not known to the end of the day yet.

A day counts once its prices are known to its end, today as well: tomorrow only after the auction has decided all of it. A day on which every price above zero is a fixed payment is judged by these prices only, so hours without a payment (while the exchange price is negative, for example) do not make a best time.

The attributes `period_count_today` and `period_count_tomorrow` count the periods that start on that day, like those of the best and peak price periods, so one that began yesterday evening is not counted today.

The binary sensor also lists all periods of today and tomorrow in `periods`, each with start, end and the lowest, highest and mean price.

```yaml
automation:
  - alias: "Feed stored energy into the grid at the best time"
    triggers:
      - trigger: state
        entity_id: binary_sensor.<home_name>_best_feed_in_period
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.battery_discharge_to_grid
```

The periods do not know how full your battery is or what you use yourself. Compare **Price Difference to Feed-In** if you would rather use the energy at home.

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

`get_price` returns the feed-in price of an interval as `feed_in`, and `get_chartdata` delivers it with `price_source: feed_in`, though not together with `period_filter`: best and peak price periods are those of the price you pay. The best feed-in periods are the attribute `periods` of **Best Feed-In Period**. The field is missing where nothing says what you get, for example outside of the times of a fixed payment if your source does not tell the exchange price.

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
