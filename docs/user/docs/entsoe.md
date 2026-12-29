---
sidebar_label: 🌍 Exchange Prices (ENTSO-E)
---

# Exchange Prices from ENTSO-E

ENTSO-E is the association of the European transmission system operators. Its [Transparency Platform](https://transparency.entsoe.eu) publishes the day-ahead prices of nearly every price zone in Europe. Use it if your contract follows the electricity exchange and [Energy-Charts](energy-charts.md) does not have your zone, or if you prefer the official publication.

You need a free account and a token of your own. You get the same sensors, periods, actions and cards as with any other source.

:::info Not affiliated with ENTSO-E
The prices come from the ENTSO-E Transparency Platform. ENTSO-E neither supports nor endorses this integration.
:::

:::warning This source is new
It has not been tested with a real token yet. Compare the first prices with those on the website.
:::

## Supported price zones

| Country | Zones | Prices in |
|---------|-------|-----------|
| Austria, Belgium, Bulgaria, Croatia, Estonia, Finland, France, Greece, Ireland, Latvia, Lithuania, Netherlands, Portugal, Slovakia, Slovenia, Spain | one each | EUR |
| Germany and Luxembourg | one together | EUR |
| Italy | `IT-North`, `IT-Centre-North`, `IT-Centre-South`, `IT-South`, `IT-Calabria`, `IT-Sicily`, `IT-Sardinia` | EUR |
| Czechia | one | CZK |
| Denmark | `DK1`, `DK2` | DKK |
| Hungary | one | HUF |
| Norway | `NO1` to `NO5` | NOK |
| Poland | one | PLN |
| Romania | one | RON |
| Sweden | `SE1` to `SE4` | SEK |
| Switzerland | one | CHF |

## Get a token

1. Register at [transparency.entsoe.eu](https://transparency.entsoe.eu)
2. Write an email to `transparency@entsoe.eu` with the subject `Restful API access` and your registered email address in the text
3. Wait for the answer. It can take three working days
4. Sign in on the website, open **My Account** and create the token

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **ENTSO-E** as the source of the prices
4. Enter your token
5. Select your price zone
6. Enter your [price components](price-components.md). **Until then, all prices are too low**

To add another zone or another home later, select **Add home** on the page of the integration.

## Data updates

Tomorrow's prices are published around 13:00. The integration looks for them from then on every 15 minutes until it has them.

- Where a zone has several day-ahead auctions, the integration uses only the main one, which is the coupled European one where the zone takes part in it.
- Prices in euro are converted with the last [rate of the European Central Bank](https://www.ecb.europa.eu) from before the auction. Your supplier may use another rate, so expect small differences outside the euro.
- The integration works out the [price levels](energy-charts.md#price-levels), because the exchange states none.

## Limitations

- Several homes can be in one price zone, see [Several homes in one zone](energy-charts.md#several-homes-in-one-zone).
- In Ireland and Portugal, the price of the last hour of a day (23:00 to midnight) comes with the auction of the next day. Until about 13:00, today ends an hour early, and so does tomorrow after that. This affects the average, the lowest and the highest price of the day.
- When the Transparency Platform is down, the integration uses the prices it already has. There is no second source that stands in.
