---
id: 20270101-forecast-kept-over-a-restart
status: accepted
---

# Keep the last forecast over a restart, apart from the prices

## Context

The record on [periods from the forecast](20270101-periods-from-the-forecast.md) did not store the forecast, so each restart asked a server that
a volunteer runs, and sensors, cards and periods of tomorrow were empty until it answered, or for good if it did not. The
rest of that record stands.

## Decision

`coordinator/forecast_store.py` keeps the last answer of each forecast, also of wind and sun, in one file for all homes.
What is stored is what the server said, without fees. A stored forecast counts like one in memory: nobody is asked again
before it is due, and it is dropped a day after it came.

## Considered options

- **In the interval pool, marked.** Every reader would have to skip them, as the other record says.
- **No end.** A forecast changes with the weather; after a day, plans would rest on a guess that is known to be outdated.
