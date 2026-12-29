# FAQ - Frequently Asked Questions

Common questions about the Electricity Prices integration.

## General Questions

### Why don't I see tomorrow's prices yet?

The day-ahead auction publishes tomorrow's prices around **13:00 CET**. Tibber, Octopus (with a dynamic tariff) and the exchange services pass them on after that. A fixed or time-of-use tariff of Octopus follows rules, so its prices do not depend on the auction.

- **Before publication**: The sensors for tomorrow have no value
- **After publication**: Integration automatically fetches new data within 15 minutes
- **No manual refresh needed** - polling happens automatically

### How often does the integration update data?

- **Checking for data**: Every 15 minutes. The price source is only asked for prices that are not stored yet, such as tomorrow's from 13:00
- **Homes and contracts**: Once a day
- **Sensor updates**: On quarter-hour boundaries (00, 15, 30, 45 minutes)

### Can I use several homes?

Yes. Select all of them during setup, or add one later with **Add home** on the page of the integration. Each home gets its own device, sensors and settings. See [Adding another home](configuration.md#adding-another-home).

### Which price source should I take?

See [Choose a price source](choose-a-source.md). Customers of Tibber or of Octopus Energy in Germany take their supplier's source; with another dynamic contract, take exchange prices.

### Does this work without Tibber?

Yes. Customers of [Octopus Energy Germany](octopus-germany.md) use the login of the Octopus app. With another contract that follows the electricity exchange, use [exchange prices](exchange-prices.md) and enter the fees of your supplier and your grid. Its [Energy-Charts](energy-charts.md) service needs no account and covers [15 European price zones](energy-charts.md#supported-price-zones), among them Germany, Austria, Switzerland and the Netherlands. For nearly all other zones in Europe, choose [ENTSO-E](entsoe.md) with a free token; it can also stand in for Energy-Charts. [Nord Pool](nord-pool.md) works without an account too, but its website terms do not permit automatic extraction, so you use it at your own risk.

For [Tibber](tibber.md) as the price source, you need a Tibber contract and an access token.

## Configuration Questions

### What are good values for price thresholds?

**Default values work for most users:**
- High Price Threshold: 10% above the trailing 24-hour average
- Low Price Threshold: 10% below it

**Adjust if:**
- You're in a market with high volatility → increase thresholds
- You want more sensitive ratings → decrease thresholds
- Seasonal changes → review every few months

### How do I optimize Best Price Period detection?

**Key parameters:**
- **Flex**: 15-20% is optimal (default 15%)
- **Min Distance**: 5-10% recommended (default 5%)
- **Rating Levels**: Start with "CHEAP + VERY_CHEAP" (default)
- **Relaxation**: Keep enabled (helps find periods on expensive days)

See [Period Calculation](period-calculation.md) for detailed tuning guide.

### Why do I sometimes only get 1 period instead of 2?

This happens on **high-price days** when:
- Few intervals meet your criteria
- Relaxation is disabled
- Flex is too low
- Min Distance is too strict

**Solutions:**
1. Enable relaxation (recommended)
2. Increase flex to 20-25%
3. Reduce min_distance to 3-5%
4. Add more rating levels (include "NORMAL")

## Troubleshooting

### Sensors show "unavailable"

**Common causes:**
1. **Token or password no longer valid** → Home Assistant asks you to sign in again
2. **No internet connection** → Check the network of Home Assistant
3. **Price source down** → Check the website of your source; Tibber has [status.tibber.com](https://status.tibber.com)
4. **Integration not loaded** → Restart Home Assistant

### Best Price Period is ON all day

This means **all intervals meet your criteria** (very cheap day!):
- Not an error - enjoy the low prices!
- Consider tightening filters (lower flex, higher min_distance)
- Or add automation to only run during first detected period

### Prices are in wrong currency or wrong units

**Currency** is determined by your contract or your price zone (cannot be changed).

**Display mode** (base vs. subunit) is configurable:
- Change it in the [settings of your home](configuration.md#settings-of-a-home), under **Currency Display**
- Options:
  - **Base currency**: €/kWh, kr/kWh (stored at 4 decimal places, default display: 2 decimals, e.g., 0.25)
  - **Subunit**: ct/kWh, øre/kWh (stored at 2 decimal places, default display: 1 decimal, e.g., 25.3)
- Smart defaults: EUR → subunit, NOK/SEK/DKK → base currency
- You can increase the displayed decimals per entity in the HA UI (see [Currency Display](config-currency.md))

If you see unexpected units, check your configuration in the integration options.

### Tomorrow data not appearing at all

**Check:**
1. It is after 14:00 CET; before that, the prices may simply not be published yet
2. Home Assistant does not ask you to sign in again
3. The logs show no errors of your price source (`/config/home-assistant.log`)
4. Your supplier's app already shows tomorrow's prices

## Automation Questions

:::tip Entity ID tip
`<home_name>` is a placeholder for your home's display name in Home Assistant. Entity IDs are derived from the displayed name (localized), so the exact slug may differ. **Can't find a sensor?** Use the **[Entity Reference (All Languages)](sensor-reference.md)** to search by name in your language.
:::

### How do I run dishwasher during cheap period?

<details>
<summary>Show YAML: Dishwasher During Cheap Period</summary>

```yaml
automation:
  - alias: "Dishwasher during Best Price"
    trigger:
      - platform: state
        entity_id: binary_sensor.<home_name>_best_price_period
        to: "on"
    condition:
      - condition: time
        after: "20:00:00"  # Only start after 8 PM
    action:
      - service: switch.turn_on
        target:
          entity_id: switch.dishwasher
```

</details>

See [Automation Examples](automation-examples.md) for more recipes.

### Can I avoid peak prices automatically?

Yes! Use Peak Price Period binary sensor:

<details>
<summary>Show YAML: Avoid Peak Prices Automatically</summary>

```yaml
automation:
  - alias: "Disable charging during peak prices"
    trigger:
      - platform: state
        entity_id: binary_sensor.<home_name>_peak_price_period
        to: "on"
    action:
      - service: switch.turn_off
        target:
          entity_id: switch.ev_charger
```

</details>

---

💡 **Still need help?**
- [Troubleshooting Guide](troubleshooting.md)
- [GitHub Issues](https://github.com/jpawlowski/ha-electricity-prices/issues)
