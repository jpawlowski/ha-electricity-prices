---
sidebar_label: 📈 Exchange Prices (Energy-Charts)
---

# Exchange Prices from Energy-Charts

Many electricity contracts follow the price at the electricity exchange: each quarter hour costs what the day-ahead auction decided, plus the fees of your supplier and your grid. If you have such a contract, you do not need an account with Tibber. Select **Energy-Charts** as the price source, choose your price zone and enter your fees.

You get the same sensors, periods, actions and cards as with any other source.

:::info Not affiliated with Energy-Charts or SMARD
The prices come from [Energy-Charts](https://www.energy-charts.info) of the Fraunhofer Institute for Solar Energy Systems ISE and from [SMARD](https://www.smard.de) of the German Federal Network Agency (Bundesnetzagentur), under the license [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Neither of them supports or endorses this integration.
:::

## Supported price zones

| Zone | Country | Prices in |
|------|---------|-----------|
| `DE-LU` | Germany and Luxembourg | EUR |
| `AT` | Austria | EUR |
| `BE` | Belgium | EUR |
| `CH` | Switzerland | CHF |
| `CZ` | Czechia | CZK |
| `DK1`, `DK2` | Denmark, west and east | DKK |
| `FR` | France | EUR |
| `HU` | Hungary | HUF |
| `IT-North` | Italy, north | EUR |
| `NL` | Netherlands | EUR |
| `NO2` | Norway, south | NOK |
| `PL` | Poland | PLN |
| `SE4` | Sweden, south | SEK |
| `SI` | Slovenia | EUR |

Other zones are missing because their prices may not be passed on. For those, use [ENTSO-E](entsoe.md). [Nord Pool](nord-pool.md) has some of them too, at your own risk.

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Energy-Charts** as the source of the prices
4. Select your price zone
5. Enter your [price components](#price-components)

To add another zone or another home later, select **Add home** on the page of the integration.

## Several homes in one zone

Everybody in a zone has the same price at the exchange, but not the same fees. The grid fee, above all, differs from place to place. So you can set up each home of its own, also when several are in the same zone.

**Example:** you have a house in Hamburg and a holiday house in the Allgäu, both in `DE-LU`. Select **Add home**, choose Germany and Luxembourg again and give the second one a name, such as "Holiday house". Each home has its own device and sensors, and its own price components: enter the grid fee of the house in Hamburg for the one, that of the holiday house for the other.

The prices of a zone are fetched once for all homes and views in it, so another home costs the source no further request.

## Price components

**Until you enter your fees, all prices are too low**, and percentages and price levels swing far more than what you pay. Enter them under [Price Components](price-components.md); the list starts with what households in your country usually pay.

**Example for Germany:** 7.5 ct for margin, tax and levies, 8 ct grid fee and 19 % VAT turn an exchange price of 10 ct into 30.35 ct per kWh.

## Price levels

The exchange states no price level, so the integration works it out: it compares what you pay with your average of the three days before, the way Tibber does it.

| Level | Price compared with the average |
|-------|--------------------------------|
| **VERY_CHEAP** | up to 60 % |
| **CHEAP** | up to 90 % |
| **NORMAL** | below 115 % |
| **EXPENSIVE** | below 140 % |
| **VERY_EXPENSIVE** | 140 % and more |

The limits were compared with Tibber's levels on two days in November 2026. The levels matched in every quarter hour. The prices of those days never reached the limits at 60 % and 140 %, so those two are not confirmed.

## Data updates

Tomorrow's prices are published around 13:00. The integration looks for them from then on every 15 minutes until it has them.

- **Energy-Charts** is asked first. When it does not answer, the same prices come from **SMARD** for the next hour. Where its answer has gaps, SMARD fills them.
- **Exchange rates** come from the [European Central Bank](https://www.ecb.europa.eu). A day is converted with the last rate from before its auction. Your supplier may use another rate, so expect small differences outside the euro.

## Limitations

- The price components apply to all days that are shown. A [time-travel view](time-travel.md) also calculates the past with the components of today.
