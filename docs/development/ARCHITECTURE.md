# Architecture Overview

How the Electricity Prices & Planning custom integration is built: what each package does, how a price travels from
its source to an entity, and where the deeper topics are documented.

| Topic                                         | Document                            |
| --------------------------------------------- | ----------------------------------- |
| Price sources and how to add one              | [`PROVIDERS.md`](PROVIDERS.md)      |
| Best and peak price periods                   | [`PERIODS.md`](PERIODS.md)          |
| Storage files, in-memory caches, invalidation | [`CACHING.md`](CACHING.md)          |
| Time-travel views                             | [`TIME_TRAVEL.md`](TIME_TRAVEL.md)  |
| What the recorder keeps, long-term statistics | [`RECORDER.md`](RECORDER.md)        |
| Why a choice was made                         | [`decisions/`](decisions/README.md) |

## Directory structure

```text
custom_components/electricity_prices/
├── __init__.py              # async_setup (service actions), setup and unload of an entry, PLATFORMS
├── config_flow.py           # Discovery shim; the flow lives in config_flow_handler/
├── const.py                 # Constants, option keys, currency helpers
├── data.py                  # Runtime data types
├── diagnostics.py           # Redacted diagnostics
├── repairs.py               # Fix flows of the repair issues
├── time_travel.py           # Helpers for time-travel subentries
├── services.yaml            # Service action definitions (legacy filename)
├── api/                     # Price sources: provider.py (the interface), account.py, interval.py, exceptions.py
│   ├── tibber/              # One folder per source (see PROVIDERS.md)
│   ├── octopus_germany/     # Tariffs of Octopus Energy Germany
│   ├── exchange/            # The source "Exchange prices": asks services that stand in for one another
│   ├── smard/               # Service: exchange prices from SMARD
│   ├── entsoe/              # Service: exchange prices from ENTSO-E
│   ├── nord_pool/           # Service: exchange prices from Nord Pool
│   └── epex_predictor/      # Price forecasts, behind forecast.py
├── coordinator/             # Data update coordinator
│   ├── core.py              # ElectricityPricesDataUpdateCoordinator
│   ├── price_forecast.py    # Price forecast, apart from the published prices
│   ├── battery.py           # The plan of each battery, made again when prices, time or charge move
│   ├── household.py         # Consumption and sun of the house, from the Energy dashboard of Home Assistant
│   ├── price_data_manager.py# User data and the subscription phase; prices through the interval pool
│   ├── interval_pool/       # Persistent store of every fetched price interval
│   ├── data_transformation.py # Enrichment, day patterns, periods -> coordinator.data
│   ├── periods.py           # ElectricityPricesPeriodCalculator, hash-cached
│   ├── time_service.py      # ElectricityPricesTimeService, the one clock
│   ├── listeners.py         # Quarter-hour and 30-second refresh timers
│   ├── midnight_handler.py  # Midnight turnover, exactly once per day
│   ├── cache.py             # Persistent user data and timestamps
│   ├── repairs.py           # Runtime repair issues
│   ├── helpers.py, constants.py
├── config_flow_handler/     # user_flow.py, home_flow.py, view_flow.py, options_flow.py, schemas/, validators/
├── sensor/                  # core.py, definitions.py, value_getters.py, calculators/, attributes/
├── binary_sensor/           # core.py, definitions.py, attributes.py
├── number/, switch/         # Runtime overrides of period settings
├── entity/                  # ElectricityPricesEntity (base.py), base of every entity
├── entity_utils/            # device.py (the one DeviceInfo of a home or view), attribute, icon, colour and window helpers
├── logic/                   # Computation without Home Assistant, called by coordinator/ and service_actions/
│   ├── period_handlers/     # The period algorithm (see PERIODS.md)
│   ├── charging/            # The plan_charging planners
│   ├── battery/             # Plans a battery from prices, consumption and sun; its docstring gives the shape of a plan
│   ├── household/           # What the house will consume and its sun bring, per quarter hour
│   ├── own_sun.py           # What a run costs with the sun left over, for the search actions
│   ├── price/               # Price components, levels, volatility, ratings, gap tolerance, aggregation, price trend
│   ├── stats.py, trend.py, price_window.py, subscription.py
│   ├── const.py             # The constants it needs; const.py re-exports them
│   └── time.py              # TimeSource, the clock methods it may call
├── utils/                   # Helpers that read coordinator data or the home timezone: average.py, price_lookup.py, day_outlook.py, translations.py, …
├── service_actions/         # One module per action; plan_charging plans with logic/charging/, plan_battery with logic/battery/
├── frontend/                # The bundled dashboard cards (frontend/cards/)
├── blueprints/              # Automation and script blueprints shipped with the integration
├── translations/            # Home Assistant translations (de, en, nb, nl, sv)
├── custom_translations/     # Strings outside Home Assistant's schema
└── brand/                   # Brand images
```

## Accounts, homes and views

```text
config entry = account at one price source (credentials)
├── subentry "home"         one per home: its settings, device, entities, coordinator and interval pool
└── subentry "time_travel"  a view of one home at another time, with a coordinator and pool of its own
```

`entry.runtime_data` (`data.py`) holds both as `homes` and `views`, by subentry ID. Settings and identity of a home are
read through `ElectricityPricesHomeConfig` (`utils/home_config.py`) only. Its `home_id` is the ID at the source and is
not unique for price zones; its `key` is ([decision](decisions/20261229-several-homes-per-price-zone.md)). Why:
[the decision record](decisions/20261216-account-entry-home-subentry.md).

## Data flow

```text
Price source
      │  api/<provider>/ (ElectricityPricesProvider)
      ▼
coordinator/core.py ──► price_data_manager.py ──► interval_pool/ (fetch only what is missing)
      │
      ▼
data_transformation.py: enrich every interval, detect day patterns, calculate periods
      │
      ▼
coordinator.data ──► sensor/, binary_sensor/, number/, switch/, service_actions/, cards
```

1. **Setup.** `async_setup()` registers the service actions; `async_setup_entry()` creates the price source of
   the account, an interval pool and a coordinator for each home and each time-travel view, and forwards the four
   platforms. A home that fails leaves the others running; setup is retried when all of them fail.
2. **Fetch.** The coordinator updates every `UPDATE_INTERVAL`. The account (homes, contract, currency) is
   refreshed daily and kept in `coordinator/cache.py`. Prices come from the interval pool, which asks the API only
   for intervals it does not hold yet. For a source with price zones, the pools of an entry ask through
   `coordinator/shared_prices.py`, so a zone is fetched once for all homes and views in it. For exchange prices,
   `api/exchange/` then asks the chosen services in their order, one whole delivery day from one of them, and notes on
   every interval which delivered it (`delivered_by`).
3. **Complete.** `coordinator/price_completion.py` adds the price components of the home (`logic/price/components.py`) that the
   source does not contain, the feed-in price (`feed_in`) for a home that has one, and the price level (`logic/price/level.py`) unless the source's own still holds.
4. **Enrich.** `ElectricityPricesDataTransformer` passes every quarter-hour interval through
   `enrich_price_info_with_differences()` (`logic/price/rating.py`). It compares each price with the trailing 24-hour
   average and adds the `difference` in percent and the `rating_level`, with hysteresis and gap tolerance against
   flicker; it also smooths isolated changes of the source's own `level`:

   ```python
   {"startsAt": "…T14:00:00+01:00", "total": 0.2534, "level": "NORMAL"}  # from the source
   {"startsAt": "…T14:00:00+01:00", "total": 0.2534, "level": "NORMAL",
    "difference": 9.6, "rating_level": "NORMAL"}                         # after enrichment
   ```

   An interval without 24 hours of earlier prices gets no rating.

5. **Periods.** Day patterns are detected first, then `ElectricityPricesPeriodCalculator` finds the best and peak price
   periods, cached by a hash of prices and settings ([`PERIODS.md`](PERIODS.md)).
6. **Publish.** `coordinator.data` holds `priceInfo` (one flat list of enriched intervals, from the day before yesterday to tomorrow),
   `pricePeriods`, `dayPatterns`, `currency` and `home_id`. A home with the price forecast on also has `priceForecast`,
   the predicted intervals after `priceInfo`, which only the forecast sensor and `include_forecast` read, and
   `forecastPeriods`, tomorrow's periods worked out from them, which the period sensors name as a forecast
   ([decision](decisions/20270101-periods-from-the-forecast.md)). Entities read only from there.

Prices are never used raw: entities, periods and actions all rely on the enriched fields.

## Core components

### Price sources

`api/` imports nothing from `homeassistant` or the rest of the integration (`script/architecture-check` enforces it):
the caller hands the source the shared aiohttp session, the finished `User-Agent` and the clock. Each source is one
folder that translates its answers into the neutral types of `api/` and maps failures to the exceptions in
`api/exceptions.py` without retrying; the coordinator's next update is the retry. `interval_pool/conversion.py` turns
its prices into the quarter hours the pool stores. [`PROVIDERS.md`](PROVIDERS.md) has the interface.

### Coordinator

`ElectricityPricesDataUpdateCoordinator` (`coordinator/core.py`) owns the update cycle and composes the helpers beside it:
`ElectricityPricesPriceDataManager` (user data, subscription phase, price fetching), `ElectricityPricesDataTransformer`,
`ElectricityPricesPeriodCalculator`, `ElectricityPricesListenerManager`, `ElectricityPricesMidnightHandler`,
`ElectricityPricesRepairManager` and `ElectricityPricesLifecycle` (fetch tracking and the data lifecycle state). Failures follow the shared contract in [`AGENTS.md`](../../AGENTS.md).

### Interval pool

`coordinator/interval_pool/` keeps every fetched interval in a store file per home and view: `fetcher.py` checks
coverage and fetches the gaps, `index.py` looks intervals up by timestamp, `garbage_collector.py` evicts what lies
outside the protected window, `storage.py` persists the pool, and `manager.py` ties it together. Prices live only
here; [`CACHING.md`](CACHING.md) has the storage layout. The pool fetches from the price source it was built with and
gets the home from the price data manager; a service action asks for a range through
`coordinator.async_get_intervals()` and never touches the source.

### Time service

`ElectricityPricesTimeService` (`coordinator/time_service.py`) is the one clock: the current interval, day boundaries,
rounding to the nearest quarter hour with a small tolerance for scheduling jitter. A time-travel view gets a shifted
instance from `_create_time_service()`, so everything that reads `coordinator.time` follows the view
([`TIME_TRAVEL.md`](TIME_TRAVEL.md)).

### Subscription phases

`logic/subscription.py` sorts a contract into pending, active or ended. A pending contract has no prices yet, so only
diagnostic entities exist; once it starts, the coordinator schedules one reload of the entry. An ended contract
fetches nothing new: the clock is clamped to its last quarter hour and intervals from its end on are dropped, so
its last day stays "today".

## Timers and listeners

Three timers drive the integration:

| Timer                 | Where                      | Does                                                           |
| --------------------- | -------------------------- | -------------------------------------------------------------- |
| The coordinator's own | `DataUpdateCoordinator`    | Fetches; runs at an installation-specific offset               |
| Quarter hour          | `coordinator/listeners.py` | At :00, :15, :30 and :45, notifies the time-sensitive entities |
| Every 30 seconds      | `coordinator/listeners.py` | Notifies the timing entities (remaining minutes, progress)     |

Only the first fetches; the other two refresh entities from data already held, so a price changes at the boundary
without an API call ([decision](decisions/20261123-fetch-timer-and-boundary-timers.md)). Midnight turnover is an
atomic date check in `coordinator/midnight_handler.py`: whichever timer reaches the new day first performs it.

Leaked listeners and timers are guarded by `tests/test_resource_cleanup.py`, `tests/test_coordinator_shutdown.py`,
`tests/test_timer_scheduling.py` and `tests/test_sensor_timer_assignment.py`.

## Sensor platform

The sensor platform splits calculation from presentation:

- `sensor/definitions.py` holds the entity descriptions, grouped by how their value is calculated, with their
  declared attributes (`attributes=`, shared sets in `sensor/attribute_sets.py`).
- `sensor/value_getters.py` maps every key to the calculator method that produces its value.
- `sensor/calculators/` holds one calculator per kind — interval, rolling hour, daily statistics, 24-hour window,
  trend, volatility, timing, metadata, time travel — all based on `ElectricityPricesBaseCalculator`. The data lifecycle
  status comes from `coordinator.lifecycle` instead, which diagnostics read as well.
- `sensor/attributes/` builds the attribute dicts. The trend and volatility calculators are the exception: they build
  their attributes in the same pass as the value
  ([decision](decisions/20261123-trend-volatility-calculators-build-attributes.md)).
- `sensor/core.py` (`ElectricityPricesSensor`) is the entity: lifecycle, state restore, delegation to the calculators.

Binary sensors follow the same idea in one package: `binary_sensor/definitions.py`, `attributes.py` and `core.py`.
Attribute names, recorder exclusions and a runtime check all derive from the declarations
(`utils/attribute_specs.py`, [`RECORDER.md`](RECORDER.md)).

"Hour" means two windows: rolling-hour sensors use a centred window of five intervals that moves every quarter hour,
charts group by clock hour (`aggregate_to_hourly()` in `utils/chart_formatters.py`).

## Service actions

`service_actions/` has one module per action — price lookup, cheapest and most expensive blocks and hours,
scheduling, chart data, ApexCharts and dashboard YAML, user data refresh — registered by `async_setup_services()`
from `async_setup()`. `logic/charging/` holds the planners behind `plan_charging`.

## Batteries

A battery is a subentry of type `battery` with a device under that of its home. `coordinator/battery.py` hands the
prices of the home, the outlook of `coordinator/household.py` and the state of charge to `logic/battery/`, in a thread,
and `sensor/battery.py` shows the result. `plan_battery` uses the same planner.

## Automation memory

`utils/automation_memory.py` keeps a few values per automation for the blueprints, in a store of its own that is loaded
in `async_setup()`, apart from config entries. It is changed through actions, one step at a time, and fires a wake-up
event for times a blueprint waits for.

## Dashboard cards

`frontend/` serves the cards in `frontend/cards/` as a static directory whose URL carries the version, and loads them
into every frontend with `add_extra_js_url`. They are plain web components as native ES modules, without a build step
([decision](decisions/20261123-cards-plain-es-modules.md)); the release zip adds a gzip copy of each.

- The modules form layers, listed in the header of the entry `electricity-prices-cards.js`; the editors in `editors.js`
  load on demand.
- Every card extends `ElectricityPricesCardBase` (`base.js`): entities, appearance, actions, gestures. A card can show
  another card in a window (`electricity-prices-card-window`), declared by its `windowCards`; its editor then nests the
  other card's real editor one level down (`nestedCards`).
- The energy card extends the chart card through hooks and adds the Energy dashboard's solar forecast, production,
  battery and grid. Its data comes from `energy/get_prefs`, `energy/solar_forecast` and
  `recorder/statistics_during_period`, cached once per page (`solarData()`). The plan of a home battery (`battery.js`)
  comes from the attributes of its recommendation sensor, found through the battery device's `via_device_id`.
- All cards read the price sensor through `priceState()` (`data.js`), which applies the `price_source` option. With
  `feed_in`, it takes the prices from `outlook_quarters.feed_in`, without levels, and `homePeriods()` returns the best
  feed-in periods instead of the best and peak price periods.
- `reload.js` tells a page that stayed open across an update that its cards are outdated, using the websocket command
  `electricity_prices/frontend`.

## Repairs

`coordinator/repairs.py` raises and clears the runtime issues: tomorrow's prices missing in the evening, persistent
rate limits, an API outage after `OUTAGE_REPAIR_DELAY`, and a home gone from the account. They survive a restart and
are deleted once their problem is gone; outage and rate limit are persistent, as only memory counted them. `home_not_found` is fixable in `repairs.py`,
which also confirms notices that are only to read. Every home has issues of its own, linked to its subentry;
time-travel views raise none.

## Key design decisions

Records live in [`decisions/`](decisions/README.md); its index says which are in force.

## AI agent context

Agent-facing content is layered so each piece loads only when relevant:

| Layer                             | Loaded                      | Contains                                          |
| --------------------------------- | --------------------------- | ------------------------------------------------- |
| `AGENTS.md`                       | always                      | project identity, workflow rules, validation loop |
| `.agents/instructions/*.md`       | per touched file            | passive style rules for one file type or area     |
| `.agents/skills/*/SKILL.md`       | when a task matches         | active procedures for a specific kind of work     |
| `docs/development/`, `docs/user/` | when a human or agent reads | explanations, decisions, guides — this document   |

This integration's own rules are the `tibber.*` instruction files and the `electricity-periods` skill; the routing table
in [`AGENTS.md`](../../AGENTS.md) names each. One copy of each instruction file serves GitHub Copilot and VS Code
(`applyTo`) and Claude Code (`paths`, through the `.claude/rules/instructions` symlink); Codex and OpenCode rely on
the routing table. The skill catalogue is [`.agents/skills/README.md`](../../.agents/skills/README.md); working with
agents here: [`AI_AGENTS.md`](AI_AGENTS.md).

## Testing

Tests live in `tests/` and run with `script/test`. Many exercise a whole coordinator on sample prices; entity tests
assert on `hass.states`, and `tests/test_entity_attributes.py` runs every entity to check its declared attributes.
The procedure: `haci-testing` (plugin `haci-quality`).

## Dependencies

The runtime requirements are in `manifest.json`, the minimum Home Assistant version in `hacs.json`; development
dependencies are pinned in `requirements*.txt` and the toolchain in `mise.toml`.
