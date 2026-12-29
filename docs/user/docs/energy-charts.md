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

Other zones are missing because their prices may not be passed on.

## Setup

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Energy-Charts** as the source of the prices
4. Select your price zone
5. Enter your [price components](#price-components)

To add another zone later, select **Add home** on the page of the integration.

## Price components

**Until you enter your fees, all prices are too low**, and percentages and price levels swing far more than what you pay. Open them at:

**Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **🧾 Price Components**

The price you pay is calculated like this:

```text
(exchange price × (1 + markup) + fixed surcharges + grid fee) × (1 + VAT)
```

Enter **net** amounts. The unit is the one you chose under [Currency Display](config-currency.md), for example ct/kWh.

| Setting | What belongs in it |
|---------|--------------------|
| **Markup** | What your supplier adds in percent of the exchange price. It also applies to a negative price and makes it more negative. |
| **Fixed surcharges** | Everything with a fixed amount per kWh except the grid fee: margin of the supplier, electricity tax, levies, concession fee |
| **Grid fee** | What your grid operator charges per kWh |
| **VAT** | Value added tax on all of it |

A change applies at once, also to the prices of the past days. The page shows what an example price becomes with the saved values. Compare a few quarter hours with the app or the bill of your supplier.

A base fee per month does not belong here: it does not change with the time of day.

**Example for Germany:** 7.5 ct fixed surcharges, 8 ct grid fee and 19 % VAT turn an exchange price of 10 ct into 30.35 ct per kWh.

### Grid fees by time of day

Some grid fees depend on the time, in Germany for example with **module 3 of § 14a EnWG**. Your grid operator publishes the times and amounts in its price sheet.

- Enter the low and the high grid fee, and the windows in which they apply, one entry per window, such as `17:00-20:00`. Outside of the windows, the normal grid fee applies.
- A window can cross midnight (`22:00-06:00`) and starts and ends on a full quarter hour. `24:00` is the end of the day.
- Times are in the time zone of the home and follow daylight saving time.
- Select the quarters of the year in which the windows apply. In the others, the normal grid fee applies all day.
- Every day of the week has the same windows.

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

- **Energy-Charts** is asked first. When it does not answer, the same prices come from **SMARD** for the next hour.
- **Exchange rates** come from the [European Central Bank](https://www.ecb.europa.eu). A day is converted with the last rate from before its auction. Your supplier may use another rate, so expect small differences outside the euro.

## Limitations

- One home per price zone. If you need two sets of price components for the same zone, that is not possible yet.
- Prices for electricity you feed in are not covered.
- The price components apply to all days that are shown. A [time-travel view](time-travel.md) also calculates the past with the components of today.
