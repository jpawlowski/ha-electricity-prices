---
sidebar_label: "🌍 Service: ENTSO-E"
---

# ENTSO-E

ENTSO-E is the association of the European transmission system operators. Its [Transparency Platform](https://transparency.entsoe.eu) publishes the day-ahead prices of nearly every price zone in Europe. It is a service of [exchange prices](exchange-prices.md): choose it if [SMARD](smard.md) does not have your zone, if you prefer the official publication, or as a second service that stands in. You need a free account and a token of your own.

:::info Not affiliated with ENTSO-E
The prices come from the ENTSO-E Transparency Platform. ENTSO-E neither supports nor endorses this integration.
:::

:::warning This service is new
It was tested with a real token for Germany and Luxembourg in December 2026, where three days of prices were the same as those of SMARD. If you are in another zone, compare the first prices with those on the website.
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

## How it delivers

- Where a zone has several day-ahead auctions, the integration uses only the main one, which is the coupled European one where the zone takes part in it.
- In Ireland and Portugal, the price of the last hour of a day (23:00 to midnight) comes with the auction of the next day. Until about 13:00, today ends an hour early, and so does tomorrow after that. This affects the average, the lowest and the highest price of the day.
- ENTSO-E often takes more than ten seconds to answer, also when it checks a token in the setup. The integration waits up to a minute for it, or half a minute where another service stands behind it for your zone and can deliver meanwhile.
- A rejected token raises a repair notice while you have another service for your zone, see [How standing in works](exchange-prices.md#how-standing-in-works).
