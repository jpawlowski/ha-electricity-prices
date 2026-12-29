---
sidebar_label: "🧭 Service: Nord Pool"
---

# Nord Pool

[Nord Pool](https://data.nordpoolgroup.com) is a power exchange that runs day-ahead auctions in the Nordic and Baltic countries and in parts of the rest of Europe. It is a service of [exchange prices](exchange-prices.md) without an account.

:::danger The terms of the website do not permit this
The terms of the Nord Pool website do not permit automatic extraction. Access may be blocked at any time, and you use this service at your own risk. The setup asks you to confirm this. For most price zones, [Energy-Charts](energy-charts.md) or [ENTSO-E](entsoe.md) are the alternative.
:::

:::info Not affiliated with Nord Pool
Nord Pool neither supports nor endorses this integration.
:::

:::warning This service is new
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

## How it delivers

- Only final prices are used. While Nord Pool marks the prices of a day as preliminary, the integration treats them as not published yet.
- Nord Pool gives the prices in the currency of the zone, so no exchange rate is involved.
- When Nord Pool refuses a request (HTTP 401, 403 or 429), the integration does not ask again for an hour, or for as long as Nord Pool says. It does not try to get around a block.
- Access can end at any time. A second service then keeps the prices coming.
- How far back Nord Pool gives prices without an account is not known. Older days may be missing, for example in a [time-travel view](time-travel.md).
