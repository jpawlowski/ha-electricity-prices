---
sidebar_label: 🧭 Exchange Prices (Nord Pool)
---

# Exchange Prices from Nord Pool

[Nord Pool](https://data.nordpoolgroup.com) is a power exchange that runs day-ahead auctions in the Nordic and Baltic countries and in parts of the rest of Europe. You need no account. You get the same sensors, periods, actions and cards as with any other source.

:::danger The terms of the website do not permit this
The terms of the Nord Pool website do not permit automatic extraction. Access may be blocked at any time, and you use this source at your own risk. The setup asks you to confirm this. For most price zones, [Energy-Charts](energy-charts.md) or [ENTSO-E](entsoe.md) are the alternative.
:::

:::info Not affiliated with Nord Pool
Nord Pool neither supports nor endorses this integration.
:::

:::warning This source is new
It has not been tested against the service. Compare the first prices with those on the website.
:::

## Supported price zones

| Country | Zones | Prices in |
|---------|-------|-----------|
| Austria, Belgium, Bulgaria, Estonia, Finland, France, Latvia, Lithuania, Netherlands | one each | EUR |
| Germany and Luxembourg | one together | EUR |
| Denmark | `DK1`, `DK2` | DKK |
| Norway | `NO1` to `NO5` | NOK |
| Poland | one | PLN |
| Romania | one | RON |
| Sweden | `SE1` to `SE4` | SEK |

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Nord Pool** as the source of the prices
4. Read the notice and tick the box to confirm that you take the risk
5. Select your price zone
6. Enter your [price components](price-components.md). **Until then, all prices are too low**

To add another zone or another home later, select **Add home** on the page of the integration.

## Data updates

Tomorrow's prices are published around 13:00. The integration looks for them from then on every 15 minutes until it has them.

- Only final prices are used. While Nord Pool marks the prices of a day as preliminary, the integration treats them as not published yet.
- Nord Pool gives the prices in the currency of the zone, so no exchange rate is involved.
- The integration works out the [price levels](energy-charts.md#price-levels), because the exchange states none.
- When Nord Pool refuses a request (HTTP 401, 403 or 429), the integration does not ask again for an hour, or for as long as Nord Pool says. It does not try to get around a block.

## Limitations

- Several homes can be in one price zone, see [Several homes in one zone](energy-charts.md#several-homes-in-one-zone).
- Access can end at any time. The integration then keeps the prices it already has, and there is no second source that stands in.
- How far back Nord Pool gives prices without an account is not known. Older days may be missing, for example in a [time-travel view](time-travel.md).
