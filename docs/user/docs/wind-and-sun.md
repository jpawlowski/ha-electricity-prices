---
sidebar_label: 🌬️ Wind and Sun
---

# Wind and sun

How much of your country's electricity consumption are wind and sun expected to cover, now and until the end of tomorrow? Use this to choose when to run things, above all if your price is the same all day.

It is for homes in Germany and Austria, whatever your price source is, and it is off until you turn it on.

## Turn it on

Open **Settings** > **Devices & services** > **Electricity Prices**, then the gear icon next to your home > **🌬️ Wind and Sun**, and turn on **Show wind and sun**.

A home in the zone of Germany and Luxembourg counts as being in Luxembourg where Home Assistant is set to Luxembourg, and then has no such page.

## The sensor

**Wind and sun** says the share for the running quarter hour, in percent. It can be above 100 %: then wind and sun are expected to produce more than the country uses.

| Attribute                   | What it says                                                        |
| --------------------------- | ------------------------------------------------------------------- |
| `forecast`                  | The share of every quarter hour from now until the end of tomorrow  |
| `best_start` and `best_end` | The three hours in a row with the most wind and sun among those     |
| `best_share`                | The mean share in these three hours                                 |
| `fetched_at`                | When the integration last got the forecasts                         |

The recorder does not keep these attributes. The history of the sensor itself is kept as long-term statistics.

To see it beside the price, choose it as the extra value of the [now card](dashboard-cards.md).

## Find the best time

The action `electricity_prices.find_wind_and_sun_block` returns the stretch of a given length with the highest mean share.

```yaml
action: electricity_prices.find_wind_and_sun_block
data:
  duration:
    hours: 2
  must_finish_by: "2026-04-12T07:00:00"
response_variable: best
```

`best.window.start` then says when to start, and `best.window.share_mean` how much wind and sun to expect. `search_range_covered` says whether the forecast reaches the end of what you asked for, and `latest_start` the latest start that meets `must_finish_by`. `search_start` and `search_end` narrow the search. If the device is not clear, because you have several homes, add `device_id`.

## Where it comes from

Both forecasts are the official ones published by the German Federal Network Agency on [SMARD](https://www.smard.de) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)): generation from wind and photovoltaics, divided by consumption. The integration reads them about every four hours, more often in the evening while tomorrow is missing. Homes of one country share the requests. If SMARD cannot be reached, the last forecast stays for a day.

## What it does not tell you

- **Nothing about CO2.** It is a share of consumption, not grams per kilowatt hour.
- **Nothing about imports and exports,** or about other renewables such as water and biomass. In Austria, water covers much of the consumption, so the share is low there.
- **Nothing about your local grid.** It is one number for the whole country.
- **It is a forecast.** The weather can turn out differently.
- **It is not the price.** A high share often goes with a low price at the exchange, but not always. In the last two weeks of December 2026 the two ran against each other in Germany (correlation -0.89), and the best six hours of a day by share matched the cheapest six for 65 % on average.
