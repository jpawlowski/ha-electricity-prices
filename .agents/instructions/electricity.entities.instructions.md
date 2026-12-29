---
name: "Electricity Entities"
description: "Attribute declarations, recorder exclusions, timestamp, sensor calculators, rolling hour, unique IDs"
applyTo: "custom_components/electricity_prices/sensor/**, custom_components/electricity_prices/binary_sensor/**, custom_components/electricity_prices/number/**, custom_components/electricity_prices/switch/**, custom_components/electricity_prices/entity/**, custom_components/electricity_prices/entity_utils/**, custom_components/electricity_prices/utils/attribute_specs.py"
paths:
  - "custom_components/electricity_prices/sensor/**"
  - "custom_components/electricity_prices/binary_sensor/**"
  - "custom_components/electricity_prices/number/**"
  - "custom_components/electricity_prices/switch/**"
  - "custom_components/electricity_prices/entity/**"
  - "custom_components/electricity_prices/entity_utils/**"
  - "custom_components/electricity_prices/utils/attribute_specs.py"
---

# Entity Instructions

**Procedure:** `haci-entity-platform` (plugin `haci-build`) — load it before adding or changing an entity. This file
adds this integration's own rules to `haci.entities` and `blueprint.entities`; where they differ, this file wins. How
the sensor platform is built: [`ARCHITECTURE.md`](../../docs/development/ARCHITECTURE.md#sensor-platform).

## Traps

- **Declare every attribute on its entity description (`attributes=`, built with `attribute()` from
  `utils/attribute_specs.py`).** The translated names, the recorder exclusions and the runtime check all derive from
  the declaration; an undeclared attribute is logged once in production and raises in tests
  (`tests/test_entity_attributes.py`). Shared sets live in `sensor/attribute_sets.py` and
  `binary_sensor/definitions.py`.
- **Deviation: sensors and binary sensors leave an attribute out of the recorder unless it is declared
  `history=True`, per entity, not with a class-level `_unrecorded_attributes`.** One class serves many entities whose
  same key is worth keeping on one and not another; `ElectricityPricesEntity._apply_recorder_exclusions()` writes into Home
  Assistant's private `_state_info`, so keep `tests/test_entity_attributes.py` green. Numbers and switches keep the
  class-level form. Details: [`RECORDER.md`](../../docs/development/RECORDER.md).
  Source: docs/development/decisions/20261123-recorder-exclusions-per-entity.md
- **Deviation: only `current_interval_price`, `current_interval_price_base` and `average_price_today` carry
  `state_class=TOTAL`; every other monetary sensor gets none, rolling present-time ones included.** The hourly
  statistics table is never purged, and the other values are derivable or forecasts.
  Source: docs/development/decisions/20261123-long-term-statistics-three-sensors.md
- **Deviation: entities may call the pure functions of `logic/` directly (rolling windows, volatility, trend).** The
  template wants entities to read only `coordinator.data`; here the per-entity variants would multiply what the
  coordinator stores. What needs Home Assistant or `coordinator_data` stays in `utils/`.
  Source: docs/development/decisions/20261214-pure-computation-in-logic.md
- **Deviation: every sensor and binary sensor keeps its `timestamp` attribute, first in the dict.** Removing or
  renaming it breaks users' automations; a new time attribute follows `blueprint.entities` and is named for what it
  means.
- **`description` is always set; the long description and `usage_tips` only with `CONF_EXTENDED_DESCRIPTIONS`.** The
  texts come from `custom_translations/` through `add_description_attributes()` in `entity_utils/attributes.py`.
- **Nothing in `sensor/attributes/` or `sensor/helpers.py` imports from `sensor/calculators/`.** The trend and
  volatility calculators build their own attribute dicts and may import from `sensor/attributes/`; the reverse
  direction makes a cycle.
  Source: docs/development/decisions/20261123-trend-volatility-calculators-build-attributes.md
- **"Hour" means two windows on purpose: rolling-hour sensors use the centred five-interval window, charts the clock
  hour. Do not unify them.** A centred window moves smoothly every quarter hour, while a chart draws each hour as a
  step from :00; the rolling sensors expose the clock hour as attributes for those who want it.
- **A new rolling-hour key goes into `ROLLING_HOUR_SENSOR_WINDOWS` in `sensor/definitions.py`.** Both the value
  (`sensor/value_getters.py`) and the window attributes (`sensor/attributes/interval.py`) read it, so a key missing
  there has one without the other.
- **Name windows with this integration's vocabulary: `trailing_*` looks back, `leading_*` ahead, `next_*` starts at
  the next interval, always with the span (`trailing_24h_max`).** Users' templates and the attribute name generator
  rely on the scheme.
- **A new entity that can only ever show what follows from one price goes into `KEYS_WITHOUT_MEANING`
  (`entity_utils/constant_price.py`)**, so that a home with a constant price starts with it disabled; in doubt it does
  not. Never rename the registry option `MARKER`: it tells these apart from what is disabled for everybody.
  Source: docs/development/decisions/20261229-constant-price-entities-disabled.md
- **The `connection` binary sensor stays available and sets `force_update`.** It reports the connection itself, so it
  must not go unavailable with the data, and every repeated state belongs in its history.
- **An entity key is part of the unique ID.** Until 2.0.0 is out, rename it freely; after that, a bare rename orphans
  the old entity with its history, so it needs a migration (`haci-breaking-changes`).
- **Build a unique ID with `entity_unique_id()` and add entities with `config_subentry_id=home.subentry_id`.** The ID
  starts with source, account and home, never with the entry ID; without the subentry, the device lands on the account.
  Source: docs/development/decisions/20261216-account-entry-home-subentry.md
- **Read the time from `coordinator.time` (or the `time` service passed in), never `dt_util.now()`.** A time-travel
  view runs the same entities on a moved clock.
  Source: docs/development/decisions/20261123-time-travel-moved-clock.md
- **An entity of the feed-in price goes into `FEED_IN_SENSORS` or `FEED_IN_BINARY_SENSOR_KEYS`**, so that it only
  exists for a home that feeds in. Do not add levels or ratings for it: they compare with an average that is often close
  to zero.
- **The best times to feed in come from `logic/feed_in_periods.py`, never from the best and peak price periods.** The
  latter compare with the average in percent; the former only uses differences between prices.
  Source: docs/development/decisions/20261229-feed-in-best-periods.md
