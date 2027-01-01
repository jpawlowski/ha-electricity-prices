---
sidebar_label: 🔮 Price Forecast
---

# Price forecast

Published prices reach to the end of tomorrow at most. A forecast says what the days after might cost, so you can decide whether the dishwasher can wait until the weekend or the car should charge today.

The integration does not predict anything itself. It can ask [EpexPredictor](https://github.com/b3nn0/EpexPredictor), an open source model of the exchange prices, fed with weather, load and past prices. It is off until you turn it on.

## Turn it on

Open **Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home → **🔮 Price Forecast**, and turn on **Fetch a price forecast**.

The page only shows where a forecast can be turned into your price:

- your zone is one of Germany, Austria, Belgium, France, the Netherlands, Sweden (SE1 to SE4), Denmark (DK1, DK2), Spain or Portugal, and
- your price source tells the price at the exchange. [Octopus Energy Germany](octopus-germany.md) does not.

### The server

By default the public server `https://epexpredictor.batzill.com` is asked. A volunteer runs it, **without any guarantee**: it can be slow, wrong or gone at any time. Please use it fairly. The integration asks about every three hours and after new prices arrived. A restart of Home Assistant does not ask again before that.

You can run your own, with Docker or as a Home Assistant app, as the [project describes](https://github.com/b3nn0/EpexPredictor#self-hosting). Then enter its address, for example `http://192.168.1.20:8000`. A free ENTSO-E key makes its forecasts better and is needed for Sweden. Its port has no password, so do not open it to the internet.

The server learns nothing about you but your price zone, the address your requests come from, and that Home Assistant with this integration sent them.

## What you get

- The [dashboard cards](dashboard-cards.md#predicted-prices) draw the predicted prices after the published ones, dashed and pale.
- The sensor **Price Forecast** shows up to when prices are predicted. Its `forecast` attribute lists the predicted prices per kWh in the base currency. The recorder does not keep it.
- While tomorrow's prices are not published yet, the integration works out tomorrow's best and peak price periods from the forecast, with your period settings. See [below](#best-and-peak-price-periods).
- The actions `get_price`, `get_chartdata`, `find_cheapest_block`, `find_cheapest_hours`, `find_most_expensive_block`, `find_most_expensive_hours`, `find_cheapest_schedule` and `plan_charging` have the option **Include forecast** (`include_forecast`). Each interval then says `forecast: true` or `false`, and `based_on_forecast` says whether the result contains predicted prices.

Predicted prices have no price level or rating, so `include_forecast` cannot be combined with level, rating or period filters. In `get_chartdata` with `output_format: array_of_arrays`, put `{forecast}` into your own `array_fields` to see the mark; the default fields have it.

`price_comparison` compares published prices with published prices. Only when the window or schedule found contains predicted prices does the comparison use them too, so `based_on_forecast: false` means that nothing in the answer is predicted.

`get_chartdata` adds the forecast only when the days you ask for reach the end of the published prices: with `day: ["today"]` not once tomorrow is published.

Without the option, every action answers with published prices only, as before. The end of a search stays the end of tomorrow unless you give a later one:

```yaml
action: electricity_prices.find_cheapest_block
data:
  duration:
    hours: 3
  search_end_offset_minutes: 5760 # four days
  include_forecast: true
response_variable: window
```

Plan with it, but act on published prices: ask again once the prices of the day are out, and only then start something you cannot undo.

## Best and peak price periods

In the morning, the sensors can already say when tomorrow will probably be cheap or expensive:

- **Best Price Start**, **Best Price Starts In**, **Best Price End** and **Best Price Duration**, and the same for the peak price, name a predicted period when no published one is left. Their attribute `forecast` is then `true`.
- **Best Price Period** and **Peak Price Period** list the predicted periods in `periods`, each with `forecast: true`, and count them in `period_count_tomorrow`.
- The [dashboard cards](dashboard-cards.md#predicted-prices) show their lines pale.

**Best Price Period** and **Peak Price Period** only turn on by published prices. If tomorrow's prices never arrive, they stay off, whatever the forecast said.

The times can change as soon as the published prices are in, usually in the early afternoon. An automation that must not follow a guess checks the attribute first:

```yaml
condition:
  - condition: template
    value_template: "{{ not state_attr('sensor.my_home_best_price_start', 'forecast') }}"
```

The forecast has to cover the whole day, and a predicted period never begins before midnight.

## How your price is worked out

A predicted price is a price at the exchange. Your [price components](price-components.md), billing by the hour and your [feed-in price](feed-in-price.md) apply to it as to published prices.

Tibber sends the finished price without listing all of it. The integration learns from the prices of the last days what comes on top of the exchange price: the VAT and the amount for each time of day. If your known prices do not follow such a rule, for example because a fee differs between weekdays and the weekend, there is no forecast for your home, and the sensor shows *Unknown*.

A fee can also differ between working days and weekends, and the last days alone do not always tell. So the forecast of such a source only covers the kinds of days it has seen: from Wednesday to Friday it usually knows working days only and ends before Saturday; once a Saturday or Sunday is among the known days, it goes on across weekends. Public holidays count like the day of the week they fall on. Exchange prices from SMARD, ENTSO-E or Nord Pool are not affected.

## Limits

- A forecast can be far off, most of all for unusual days: little wind and sun, holidays, outages of power plants. The further ahead, the less it is worth.
- Predicted prices never get a price level or rating. Apart from the periods [above](#best-and-peak-price-periods), they change no other sensor.
- Time-travel views have no forecast.
- If the server does not answer, the last forecast is kept for up to 24 hours, also over a restart.
- Swedish and Danish prices are converted from euro with the last known rate of the European Central Bank.

## Credit

Forecast by [EpexPredictor](https://github.com/b3nn0/EpexPredictor) (BSD 3-Clause), with price data from [Energy-Charts.info](https://www.energy-charts.info) and [ENTSO-E](https://transparency.entsoe.eu), and weather data from [Open-Meteo.com](https://open-meteo.com).
