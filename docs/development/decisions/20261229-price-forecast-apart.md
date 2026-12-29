---
id: 20261229-price-forecast-apart
status: accepted
rule: .agents/instructions/electricity.coordinator.instructions.md
---

# Take price forecasts from an outside source and keep them apart from published prices

## Context

Published prices end with tomorrow at most, and many loads can wait longer. A forecast helps to plan, but it is a
guess: a level, a period or an automation built on it looks exactly like one built on a fact.

## Decision

The integration has no forecast model of its own. A home can turn on an optional source behind an interface in `api/`,
first EpexPredictor, from a public or a self-hosted server.

Predicted intervals live only in `coordinator.data["priceForecast"]`, each marked `forecast`, after the published ones.
They never enter the interval pool, `priceInfo`, statistics, levels, ratings, trends, periods or an existing sensor.
One sensor shows them, and actions use them only with `include_forecast`.

The price to pay of a predicted exchange price goes through the same price components as a published one. For a source
with finished prices, the rest is fitted from the published intervals as a factor on the exchange price plus an amount
per quarter hour of the day; where the fit misses, the home gets no forecast.

## Considered options

- **A model of our own.** Needs training data, weather and care that a price integration cannot give.
- **Predicted intervals in `priceInfo`, marked.** Every reader would have to skip them, and one that forgets shows a
  guess as a price.

## Consequences

- A feature that reads prices leaves forecasts out unless it asks for them.
- The forecast is not stored: after a restart it is fetched again.
