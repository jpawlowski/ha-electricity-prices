---
sidebar_label: ⚡ Tibber
---

# Tibber

If you are a Tibber customer, the integration reads your prices and homes from your Tibber account.

:::info Not affiliated with Tibber
This integration is not an official product of Tibber and is not endorsed by it.
:::

## What you need

- A Tibber contract that is running or about to start
- An **access token** from [developer.tibber.com](https://developer.tibber.com/settings/access-token). Sign in with your Tibber login and copy the token

## Setup

:::tip Coming from Tibber Prices & Planning?
Do not set up your home again. The setup can take it over with its settings, entities and history: [Moving from Tibber Prices](move-from-tibber-prices.md).
:::

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Tibber** as the source of the prices
4. Paste your **API access token** and select **Validate Token**
5. Select your homes and then **Add homes**. Homes with a running or upcoming contract are already selected

## Homes

Each Tibber home is a device of its own, with its own sensors and settings. To add another one later, see [Adding another home](configuration.md#adding-another-home).

Tibber also tells some details of a home, which show as diagnostic entities. The grid company and the estimated annual consumption are enabled. Home type and size, main fuse, residents, heating, ventilation, grid area, meter numbers, tax types and subscription status are disabled until you enable them.

## What the price contains

Tibber sends a **total** and, separately, the **energy price** and **tax**. What the total contains differs by country:

| Country | The total includes | Add yourself |
|---|---|---|
| Germany | Everything per kWh, also the grid fee | Nothing |
| Netherlands | Everything per kWh | Nothing; the grid is paid by connection |
| Sweden | Exchange price, Tibber's margin with its certificates, VAT | Grid fee and energy tax, which the grid company bills |
| Other countries | Exchange price, Tibber's margin, VAT | Not checked yet. Compare with your bill |

Add what is missing under [Price Components](price-components.md). Monthly fees are not part of the price per kWh.

Tibber also states a [price level](sensors-ratings-levels.md) for every quarter hour. Once you add components or turn on billing by the hour, the integration works out the levels itself, because Tibber's belong to Tibber's price.

## Past prices and tomorrow

- **History:** Tibber sends earlier prices when they are needed. How far back it goes is up to Tibber. Quarter-hour prices start on 1 October 2025; an earlier hour shows as four quarter hours with the same price.
- **Tomorrow:** The prices are usually there around 13:00. The integration looks for them from 13:00 on, every 15 minutes until it has them. If they are still missing at 18:00, a repair issue tells you.

## Your token

The token is stored in Home Assistant and hidden in diagnostics. To replace it, open the **⋮** menu of the account and select **Reconfigure**. The new token has to belong to the same Tibber account. If Tibber no longer accepts the old one, Home Assistant asks for a new one.

## Limitations

- **Fixed tariff:** Tibber's API does not say what kind of contract you have, and whether it states the fixed price for customers of a fixed tariff was not tried. If the prices shown are not those of your contract, compare them with the Tibber app. Where three whole days have the same price at the setup, the home starts with [fewer entities](sensors-overview.md); one differing price enables the rest.

- Tibber limits how often a token can ask. Other integrations with the same token count too.
- The integration reads prices and home details, not your consumption or a Tibber Pulse.
- Before your supplier switch is confirmed, Tibber sends no prices. See [Contract has not started yet](troubleshooting.md#contract-has-not-started-yet-or-has-ended).
