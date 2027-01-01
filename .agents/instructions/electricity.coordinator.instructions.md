---
name: "Electricity Coordinator"
description: "Time service and time travel, subscription phases, price enrichment, timers and repair issues"
applyTo: "custom_components/electricity_prices/coordinator/**, custom_components/electricity_prices/api/**, custom_components/electricity_prices/logic/subscription.py, custom_components/electricity_prices/time_travel.py, custom_components/electricity_prices/repairs.py"
paths:
  - "custom_components/electricity_prices/coordinator/**"
  - "custom_components/electricity_prices/api/**"
  - "custom_components/electricity_prices/logic/subscription.py"
  - "custom_components/electricity_prices/time_travel.py"
  - "custom_components/electricity_prices/repairs.py"
---

# Coordinator Instructions

**Procedure:** `haci-coordinator-debug` (plugin `haci-build`) — load it when data is stale or the setup fails. This
file adds this integration's own rules to `haci.coordinator`, `blueprint.coordinator`, `haci.repairs` and
`blueprint.repairs`. The
components and the data flow: [`ARCHITECTURE.md`](../../docs/development/ARCHITECTURE.md); caches:
[`CACHING.md`](../../docs/development/CACHING.md); views: [`TIME_TRAVEL.md`](../../docs/development/TIME_TRAVEL.md).

## Traps

- **Read a home's settings and identity from `ElectricityPricesHomeConfig` (`utils/home_config.py`), never from the entry
  or its subentry.** It is the one place that knows where they are stored; `tests/test_home_config.py` checks it. A view
  reads those of its home.
  Source: docs/development/decisions/20261216-account-entry-home-subentry.md
- **"Live" means `coordinator.view is None`, not that there is no subentry**: homes and views are both subentries.

- **Only `api/<provider>/` may name a price source or read its raw answers.** Everything else works with the types of
  `api/`; how to add a source: [`PROVIDERS.md`](../../docs/development/PROVIDERS.md).
  Source: docs/development/decisions/20261216-one-folder-per-price-source.md
- **A further way to the exchange price is a service of `api/exchange/`, not a price source of its own**, and only
  exchange prices stand in for one another: no unique ID may name a service, and a delivery day comes whole from one.
  Source: docs/development/decisions/20261229-exchange-prices-one-source.md
- **Read prices through the coordinator (`coordinator.data`, `async_get_intervals()`), never from the interval pool.** The
  pool holds what the source said; `coordinator/price_completion.py` adds the price components and the level. It starts from
  `source` where an interval has it, never from a `total` it worked out before.
  Source: docs/development/decisions/20261229-price-components.md
- **Read the time from `coordinator.time`, never `dt_util.now()` — except for the price source's clock and the
  subscription phase.** A time-travel view runs the same code on a moved clock; both exceptions talk about the source,
  which lives in real time and takes that clock as `now=dt_util.now` from whoever creates it.
  Source: docs/development/decisions/20261123-time-travel-moved-clock.md
- **A time-travel date that does not exist raises `UpdateFailed` (`_check_time_travel_coverage()`); never substitute
  a nearby date.** A comparison against the wrong day is worse than none.
  Source: docs/development/decisions/20261123-time-travel-moved-clock.md
- **Never pass raw API prices on; every interval goes through `enrich_price_info_with_differences()`
  (`logic/price/rating.py`).** Entities, periods and service actions all expect the enriched fields.
- **A price forecast stays in `coordinator.data["priceForecast"]`, never in the interval pool or `priceInfo`.** Its
  only readers are the price forecast sensor and the actions called with `include_forecast`, both through
  `coordinator.price_forecast`, which holds back an old one. No other sensor, no level, rating or trend.
  Source: docs/development/decisions/20270101-periods-from-the-forecast.md
- **Periods of predicted prices stay in `coordinator.data["forecastPeriods"]`, never in `pricePeriods`, and never are the
  running one.** Read them through `upcoming_forecast_periods()` (`utils/forecast_periods.py`), which leaves out what has
  begun or is too old. What turns a binary sensor on reads `pricePeriods` only.
  Source: docs/development/decisions/20270101-periods-from-the-forecast.md
- **Fetch on the coordinator's own unsynchronised timer; the quarter-hour and 30-second timers only notify
  listeners.** Aligning the fetch to the clock would make every installation hit the source in the same second.
  Source: docs/development/decisions/20261123-fetch-timer-and-boundary-timers.md
- **Decide a subscription's phase from its status, never from a missing `current` price.** A contract that has not
  started has no current price, but neither has a running one during Tibber maintenance; and a contract `running`
  before its start is already active, because Tibber sends its prices weeks ahead.
- **Compute the subscription phase against real time (`dt_util.now()`), never `coordinator.time`.** After the end
  the time service is held back at the last interval, so the shifted clock would never see the contract end.
- **Clamp an ended subscription's clock to the start of its last quarter hour
  (`get_subscription_last_interval_start()`), never to a second before midnight.** Quarter-hour rounding turns
  23:59:59 into the next day, which has no prices.
- **Runtime issues live in `coordinator/repairs.py`, fix flows in `repairs.py`.**
- **A notice that only informs is created with `is_fixable=True` and answered with `ConfirmRepairFlow` in
  `repairs.py`.** An ignorable issue stays in the registry for good. Its translation has `title` and
  `fix_flow.step.confirm`, and no issue-level `description` — Home Assistant allows one of the two.
- **A runtime issue in `coordinator/repairs.py` survives a restart and is deleted once its problem is gone**, which
  resets the user's "ignore". `ElectricityPricesRepairManager` decides from the registry, not from flags of its own: an
  issue a restart left inactive is created again while its problem lasts, which keeps the "ignore". `is_persistent=True`
  only where the problem was counted in memory (outage, rate limit) and would take hours to report again.
- **Only a 401 from Tibber raises `ConfigEntryAuthFailed`; a 403 stays a `ElectricityPricesApiClientPermissionError` that
  the coordinator retries as `UpdateFailed`.** Home Assistant's guidance maps both to reauth, but a 403 from Tibber has
  been a passing hiccup.
  Source: docs/development/decisions/20261206-http-403-retries.md
