---
sidebar_label: "🌤️ Fixed Tariff: Use Plenty"
---

# Use electricity when there is plenty of it

:::tip Entity ID tip
`<home_name>` is a placeholder for your home's display name in Home Assistant. Entity IDs are derived from the displayed name (localized), so the exact slug may differ. **Can't find a sensor?** Use the **[Entity Reference (All Languages)](sensor-reference.md)** to search by name in your language.
:::

You pay the same price all day and have no solar panels, but you would like to run things when there is plenty of electricity. You can use the price at the electricity exchange as a signal for that.

In Germany and Austria, there is a more direct signal: [wind and sun](wind-and-sun.md) says how much of the consumption they are expected to cover. You turn it on in the settings of any home, whatever its price source, so a home with your own fixed price will do. The rest of this page is about the price at the exchange, which works in every price zone.

## What the signal means

A low exchange price usually means that there is much wind and sun compared with the demand in your price zone. A high price usually means the opposite.

- **It saves you no money.** With a fixed price, you pay the same whenever you use electricity.
- **It covers the whole price zone.** It knows nothing about the grid in your street or town, so a cheap hour at the exchange is not necessarily a good hour for your local grid.
- **The prices you see are not what you pay.** They are the prices at the exchange, without any fees or taxes.
- The integration has no data about CO2 emissions.

## Set it up

1. Add the integration and select [exchange prices](exchange-prices.md)
2. Select your price zone and the services to ask
3. At the end, select **Use the bare exchange price**. **Do not enter your fixed price** under [Price Components](price-components.md): with a fixed price entered, every quarter hour costs the same and there is no signal

If your fixed tariff is with Tibber or Octopus and you already use that source, add exchange prices as well. You then have two homes, and each action asks which one you mean, see [Choosing the home](actions.md#choosing-the-home).

:::warning Keep it out of your costs
Do not select the prices of this home in the Energy dashboard or in a cost sensor. They are not your prices, so the costs would be wrong.
:::

## Use the signal

- **[Best Price Period](period-calculation.md)** (`best_price_period`) is on during the stretches of a day with the lowest exchange prices
- **[Price level](sensors-ratings-levels.md)** says how a quarter hour compares with the last three days, from very cheap to very expensive
- **[Scheduling actions](scheduling-actions.md)** find the best window for a job of a given length
- The **[dashboard cards](dashboard-cards.md)** show the day at a glance

For example, run the dishwasher in such a period:

```yaml
automation:
  - alias: "Start the dishwasher when there is plenty of electricity"
    triggers:
      - trigger: state
        entity_id: binary_sensor.my_home_best_price_period # "my_home" is your price zone home
        to: "on"
    actions:
      - action: switch.turn_on
        target:
          entity_id: switch.dishwasher
```

There is a best price period even on a day when electricity is scarce: it is the best part of that day. If you only want to run things on good days, also check the price level.
