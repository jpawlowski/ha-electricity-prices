# Time travel

A time-travel view is a config subentry beside that of its home, named by the home's key (`home_config.key`), that reports the home as it was at a point in the
past. This page covers how it is wired; what users see is in the user guide. Why it is built this way:
[the decision record](decisions/20261123-time-travel-moved-clock.md).

## One code path, a moved clock

There is no historical code path. A view is an ordinary coordinator whose clock has been moved: the fetch window,
"today", "tomorrow", enrichment and the period calculation all derive from the coordinator's
`ElectricityPricesTimeService` (`coordinator/time_service.py`) and follow it.

The coordinator never constructs a time service directly. Every instance comes from `_create_time_service()` in
`coordinator/core.py`, which resolves the shift against real time. A fresh instance per update cycle keeps the view's
clock advancing instead of frozen; within a cycle `now()` is constant, as it is for the live coordinator.
`_propagate_time_service()` then hands it to the price data manager, the data transformer and the period calculator.

## The shift

`TimeShift` in `time_travel.py` is a frozen dataclass, not a `timedelta`, because in yearly mode the
distance to the target is not constant — leap years and DST both move it. It is resolved per cycle.

| Mode     | Target date                       | Note                                                           |
| -------- | --------------------------------- | -------------------------------------------------------------- |
| `days`   | today plus a fixed number of days | constant offset                                                |
| `yearly` | same month and day, another year  | no date on 29 February when the target year is not a leap year |

`_check_time_travel_coverage()` turns a missing date, and any date before `QUARTER_HOURLY_SINCE`, into an
`UpdateFailed`, so the view's entities go unavailable instead of showing something else.

## Each view owns its interval pool

The pool's garbage collector protects the window around its own notion of today (`get_protected_range()` in
`coordinator/interval_pool/cache.py`). A pool shared by the live coordinator and its views would have each evict the
other's window. So every coordinator has its own pool under its own storage key (`subentry_storage_id()` in
`time_travel.py`), and for a view `_propagate_time_service()` also pushes the shifted clock into that pool.

## What stays on real time

- **The price source** (`api/<provider>/`) is shared by the live coordinator and every view and gets the real clock when
  it is created. What it bases on "today", such as which of Tibber's two price queries covers a range, is a property of
  its API, not of the date a view looks at.
- **The subscription phase** (`coordinator/price_data_manager.py`) is a fact about the contract today.

Each of these call sites says so in a comment.

## Day offsets take the caller's clock

`get_intervals_for_day_offsets()` and `filter_intervals_by_day_offsets()` (`coordinator/helpers.py`) take the
caller's time service as a required `time` argument — `coordinator.time` or the one a timer handed in. "Today" is the
date of its `now()` in the home's zone, shifted for a view.

## Cache lifecycle

| Event                          | View's cache | Why                                              |
| ------------------------------ | ------------ | ------------------------------------------------ |
| Reload, Home Assistant restart | kept         | what the persistent store is for                 |
| Offset reconfigured            | dropped      | the view now points at different history         |
| Headless or realism toggled    | kept         | presentation changed, not which data is needed   |
| View or its home deleted       | dropped      | it would otherwise linger until the entry goes   |
| Entry disabled                 | dropped      | it may stay off for weeks and be stale on return |

`_async_handle_subentry_change()` in `__init__.py` reloads the entry when a home or view was added, removed, renamed or
reconfigured, and unloading then compares `_offset_signature()` to tell a moved offset from a presentation change. The
cache is dropped only after the coordinator shut down, because that writes it once more. Disabling is told apart from a reload by `entry.disabled_by`, which Home Assistant sets before it
unloads.

## Tomorrow realism

Historical data is complete, so the API would hand a view its "tomorrow" at any hour, which defeats rehearsing
automations that wait for tomorrow's prices. `_apply_tomorrow_realism()` in `coordinator/core.py` removes those
intervals from the raw data until the view's clock passes the configured arrival hour. It runs before transformation,
so enrichment and the period calculation never see the withheld day.

## Scoping

| Thing             | Home                                         | View                                               |
| ----------------- | -------------------------------------------- | -------------------------------------------------- |
| Device identifier | `{entry.unique_id}_{home_key}`               | `{entry.unique_id}_{home_key}_{subentry_id}`       |
| Entity unique ID  | `{entry.unique_id}_{home_key}_{key}`         | `{entry.unique_id}_{home_key}_{subentry_id}_{key}` |
| Stored files      | `{entry_id}_{subentry_id}`, that of the home | `{entry_id}_{subentry_id}`, that of the view       |

`{entry.unique_id}` is `{provider}_{account_id}`. Entities are added with `async_add_entities(...,
config_subentry_id=...)`, which files their device under the subentry.

A view has no settings of its own; `coordinator.home_config` is that of its home. Repairs are off for views
(`ElectricityPricesRepairManager(..., enabled=not self.is_time_travel)`): their data problems are those of the home.

Home Assistant knows no dependency between subentries, so removing a home leaves its views behind. The next setup removes
them (`_async_clean_up_removed_homes()` in `__init__.py`).

## Adding to a view

Anything that asks "what time is it?" reads `coordinator.time`, never `dt_util.now()`, apart from the three real-time
cases above.
