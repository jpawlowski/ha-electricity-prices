---
id: 20261229-wind-and-sun-share
status: accepted
---

# Show the share of wind and sun, not CO2

## Context

With a price that is the same all day, the price says nothing about when to use electricity. Users want to use it when
there is much renewable generation. SMARD publishes official forecasts of the generation from wind and photovoltaics
(series 5097) and of the consumption (411) for Germany and Austria, until at least the end of the next day. The measured
series come hours late. The CO2 data of Energy-Charts could not be reached on 29 December 2026.

## Decision

A home in Germany or Austria can turn on a sensor with forecast generation divided by forecast consumption, in percent,
and an action that finds the stretch with the highest share. Nothing is said about grams of CO2. The share is not cut off
at 100 %.

It is independent of the price source: the country of the home decides, and all homes of a country share the requests.

Planning by it is an action of its own. The price actions speak of money in their field names, costs and level filters,
so a third kind of price would have bent all of them.

When SMARD publishes and revises the two forecasts is not documented. The files are read every four hours, and hourly
after 18:00 while the next day is missing; 18:00 is the deadline of the EU transparency rules for the wind and solar
forecast. On 29 December 2026 the consumption files had last changed at 09:00 to 11:30 UTC and the others around
17:00 UTC.

## Considered options

**CO2 intensity.** It answers the question better, but no source was found that is official, free, looks ahead and
could be reached.

**A third kind of price in the existing actions.** Every field, the cost estimate and the level filter would need an
exception.

## Consequences

- The sensor says nothing about imports, other renewables or the local grid, and the pages say so.
- Austria's share is low, as water covers much of its consumption.
