---
id: 20270101-periods-from-the-forecast
status: accepted
supersedes: 20261229-price-forecast-apart
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Name the next best and peak price period from the forecast, and keep the forecast apart otherwise

## Context

Price forecasts come from an outside source and were kept apart from everything else: a level, a period or an automation
built on a guess looks exactly like one built on a fact. In the morning, before tomorrow's prices are published, that
left the sensors without a next period although tomorrow could be planned roughly.

## Decision

Predicted intervals still live only in `coordinator.data["priceForecast"]`, each marked `forecast`, after the published
ones. They never enter the interval pool, `priceInfo`, statistics, levels, ratings or trends, and actions use them only
with `include_forecast`. The integration has no forecast model of its own, and the price to pay follows from the
predicted exchange price by the price components, or by a factor and amounts fitted from the published intervals.

New: tomorrow's best and peak price periods are worked out from the predicted prices with the settings of the home, and
kept in `coordinator.data["forecastPeriods"]`. The period sensors list them and name the next one, marked `forecast`.

A predicted period never is the running one: the binary sensors turn on by published prices only.

## Considered options

- **Predicted intervals in the interval pool, replaced by published ones.** Every reader would have to skip them, and
  one that forgets shows a guess as a price. The pool would also count a predicted time as fetched.
- **Predicted periods in an attribute of the forecast sensor only.** No automation could follow a guess by accident, but
  the sensors for the next period would stay empty all morning. The maintainer decided for the sensors.

## Consequences

- The next start can jump when the prices are published. An automation that must not follow a guess checks `forecast`.
- Only a day the forecast covers completely gets periods, and none spans midnight from a published day.
- A feature that reads prices or periods leaves forecasts out unless it asks for them.
- The forecast is not stored: after a restart it is fetched again.
