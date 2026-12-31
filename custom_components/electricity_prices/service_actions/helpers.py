"""
Shared utilities for service handlers.

This module provides common helper functions used across multiple service handlers,
such as entry validation, data extraction, timezone resolution, and search range handling.

Functions:
    resolve_service_target: Resolve what a call operates on - a home or one of its
        time-travel views - bundling its clock, coordinator and coordinator data
    resolve_account: Resolve the config entry of an account, for actions that concern all its homes
    resolve_home_timezone: Extract home timezone from coordinator
    localize_to_home_tz: Localize datetime to the home timezone
    calculate_end_of_tomorrow: Calculate end of tomorrow in home timezone
    floor_to_quarter_hour: Floor datetime to quarter-hour boundary
    apply_must_finish_by: Convert must_finish_by deadline to search_end
    resolve_search_range: Resolve search start/end from various input formats
    filter_intervals_by_price_level: Filter intervals by price level
    VALID_SEARCH_SCOPES: Set of valid search_scope shorthand values
    PRICE_LEVEL_ORDER: Ordered tuple of price levels (lowest to highest)

"""

from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta
import logging
from typing import TYPE_CHECKING, Any, NoReturn

from custom_components.electricity_prices.api import FORECAST_SOURCE
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientTransientError,
)
from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_BATTERY
from custom_components.electricity_prices.coordinator.interval_pool.conversion import RESOLUTION_CHANGE_DATETIME
from custom_components.electricity_prices.coordinator.price_forecast import published_until
from custom_components.electricity_prices.entity_utils.device import device_identifier
from custom_components.electricity_prices.logic.period_handlers.outlier_filtering import filter_price_outliers
from custom_components.electricity_prices.logic.time import shift_real_time
from custom_components.electricity_prices.utils.home_config import home_config_of_view, iter_home_configs
from custom_components.electricity_prices.utils.providers import get_provider, source_name
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr, service
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Interval duration in minutes (quarter-hourly resolution)
INTERVAL_MINUTES = 15

# Valid scopes for the search_scope shorthand parameter
VALID_SEARCH_SCOPES = frozenset({"today", "tomorrow", "remaining_today", "next_24h", "next_48h"})

# Price level hierarchy (lowest to highest)
PRICE_LEVEL_ORDER = ("VERY_CHEAP", "CHEAP", "NORMAL", "EXPENSIVE", "VERY_EXPENSIVE")
_PRICE_LEVEL_RANK: dict[str, int] = {lvl: i for i, lvl in enumerate(PRICE_LEVEL_ORDER)}


# Parameters that define explicit search range boundaries
_EXPLICIT_RANGE_PARAMS = frozenset(
    {
        "search_start",
        "search_end",
        "search_start_time",
        "search_end_time",
        "search_start_offset_minutes",
        "search_end_offset_minutes",
        "search_start_day_offset",
        "search_end_day_offset",
        "must_finish_by",
    }
)


def validate_search_params(call_data: dict[str, Any]) -> None:
    """
    Validate search range parameter combinations.

    Checks for mutually exclusive parameters and required co-dependencies.
    Must be called before resolve_search_range().

    Raises:
        ServiceValidationError: If parameter combinations are invalid

    """
    has_scope = "search_scope" in call_data

    # search_scope conflicts with all explicit range parameters
    if has_scope:
        # day_offset params always appear (voluptuous defaults to 0), exclude from conflict check
        conflicts = _EXPLICIT_RANGE_PARAMS - {"search_start_day_offset", "search_end_day_offset"}
        conflicting = [p for p in conflicts if p in call_data]
        if conflicting:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="scope_conflicts_with_range",
                translation_placeholders={"params": ", ".join(sorted(conflicting))},
            )

    # must_finish_by conflicts with all end-boundary parameters
    if "must_finish_by" in call_data:
        end_conflicts = {"search_end", "search_end_time", "search_end_offset_minutes"}
        conflicting_end = [p for p in end_conflicts if p in call_data]
        if conflicting_end:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="must_finish_by_conflicts_with_end",
                translation_placeholders={"params": ", ".join(sorted(conflicting_end))},
            )

    # search_start and search_start_time are mutually exclusive start-time specifications
    if "search_start" in call_data and "search_start_time" in call_data:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="start_time_conflict",
        )
    if "search_end" in call_data and "search_end_time" in call_data:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="end_time_conflict",
        )

    # day_offset without matching time parameter is meaningless
    # Schema defaults provide 0, but user explicitly setting non-zero without time is an error.
    # We detect explicit usage by checking for non-default values when time is absent.
    if "search_start_time" not in call_data and call_data.get("search_start_day_offset", 0) != 0:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="day_offset_requires_time",
            translation_placeholders={"offset_param": "search_start_day_offset", "time_param": "search_start_time"},
        )
    if "search_end_time" not in call_data and call_data.get("search_end_day_offset", 0) != 0:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="day_offset_requires_time",
            translation_placeholders={"offset_param": "search_end_day_offset", "time_param": "search_end_time"},
        )


def apply_must_finish_by(
    call_data: dict[str, Any],
    home_tz: ZoneInfo,
) -> tuple[dict[str, Any], datetime | None]:
    """Convert must_finish_by deadline to search_end.

    When must_finish_by is set, search_end is set to must_finish_by directly.
    The interval pool uses exclusive end_time (intervals with startsAt < end_time),
    so the latest found window/schedule naturally ends at search_end.

    The deadline is floored onto the quarter-hour grid first. This is what makes it
    a genuine upper bound: an off-grid deadline such as 07:05 would otherwise admit
    the 07:00 interval, whose window runs to 07:15 and overshoots by 10 minutes.
    Flooring is applied here rather than to search_end in general, because a plain
    search_end is a range bound (partial overlap is fine) while must_finish_by is a
    promise the result must not break.

    Args:
        call_data: Service call data dict.
        home_tz: Home timezone for datetime localization.

    Returns:
        Tuple of (possibly modified call_data, localized must_finish_by datetime or None).
        If must_finish_by is absent, returns the original call_data unchanged.

    """
    if "must_finish_by" not in call_data:
        return call_data, None

    must_finish_by = localize_to_home_tz(call_data["must_finish_by"], home_tz)

    modified = dict(call_data)
    modified["search_end"] = floor_to_quarter_hour(must_finish_by)
    del modified["must_finish_by"]
    return modified, must_finish_by


def validate_price_level_range(
    min_price_level: str | None,
    max_price_level: str | None,
) -> None:
    """
    Validate that min_price_level <= max_price_level in the level hierarchy.

    Raises:
        ServiceValidationError: If min level is higher than max level

    """
    if min_price_level is None or max_price_level is None:
        return

    min_rank = _PRICE_LEVEL_RANK.get(min_price_level.upper(), 0)
    max_rank = _PRICE_LEVEL_RANK.get(max_price_level.upper(), len(PRICE_LEVEL_ORDER) - 1)

    if min_rank > max_rank:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="min_level_exceeds_max",
            translation_placeholders={"min_level": min_price_level, "max_level": max_price_level},
        )


def validate_power_profile_length(
    power_profile: list[int] | None,
    duration_intervals: int,
) -> None:
    """
    Validate that power_profile length matches the number of intervals.

    Raises:
        ServiceValidationError: If lengths don't match

    """
    if power_profile is None:
        return

    if len(power_profile) != duration_intervals:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="power_profile_length_mismatch",
            translation_placeholders={
                "profile_length": str(len(power_profile)),
                "interval_count": str(duration_intervals),
                "duration_minutes": str(duration_intervals * INTERVAL_MINUTES),
            },
        )


@dataclass(frozen=True)
class ServiceTarget:
    """What a service call operates on: a home, or one time-travel view of it.

    A time-travel view runs its own coordinator on a shifted clock and keeps its own
    interval pool (see data.ElectricityPricesHomeData). Everything a service needs to
    answer against a view rather than live differs: the clock that defines "now", the
    pool the prices come from, and the coordinator data the periods were built from.
    All three are reached through the target's coordinator, so a service cannot
    accidentally mix a view's clock with the live pool.
    """

    entry: Any
    """The config entry of the account."""

    coordinator: Any
    """The coordinator of the home or of the view."""

    @property
    def subentry(self) -> Any | None:
        """Return the targeted view's subentry, or None when targeting the home itself."""
        return self.coordinator.view

    def device_id(self, hass: HomeAssistant) -> str:
        """Return the ID of the target's device, which resolves to this target again."""
        identifier = (DOMAIN, device_identifier(self.coordinator, self.subentry))
        return dr.async_get_device_id_by_identifier(hass, identifier, config_entry_id=self.entry.entry_id) or ""

    @property
    def data(self) -> dict:
        """Return the coordinator data of the target, empty before its first update."""
        return self.coordinator.data or {}

    @property
    def is_view(self) -> bool:
        """Return True when this call targets a time-travel view."""
        return self.subentry is not None

    @property
    def time(self) -> Any:
        """Return the TimeService defining "now" for this target.

        For a view this trails real time by the view's offset, which is what makes a
        relative search range ("next 24h") mean the view's next 24 hours.
        """
        return self.coordinator.time

    def now(self, home_tz: ZoneInfo) -> datetime:
        """Return the current moment for this target, in the home timezone."""
        return self.time.now().astimezone(home_tz)


def resolve_account(hass: HomeAssistant, entry_id: str) -> ConfigEntry:
    """
    Resolve the loaded config entry of an account by ID, or the only account there is.

    An account that is not loaded counts as well: which one is meant must not depend on whether another one happens to
    be down.
    """
    if not entry_id:
        accounts = _accounts(hass)
        if not accounts:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entries_found")
        if len(accounts) > 1:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="multiple_entries_no_entry_id")
        entry_id = accounts[0].entry_id
    return service.async_get_config_entry(hass, DOMAIN, entry_id)


def _accounts(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return the entries of all accounts the user has not disabled."""
    return hass.config_entries.async_entries(DOMAIN, include_ignore=False, include_disabled=False)


def _only_home(hass: HomeAssistant) -> ServiceTarget:
    """
    Return the one home there is, over all accounts, for a call that names no device.

    The error does not name the homes: Home Assistant logs it, and a home is often called by its address.
    """
    homes = [(entry, home_config) for entry in _accounts(hass) for home_config in iter_home_configs(entry)]
    if not homes:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_entries_found")
    if len(homes) > 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="several_homes_no_device_id")
    [(entry, home_config)] = homes
    return _running_target(resolve_account(hass, entry.entry_id), home_config.subentry_id)


def _running_target(entry: ConfigEntry, subentry_id: str | None) -> ServiceTarget:
    """Return the home or view of a subentry, which may have been removed or not be set up yet."""
    for running in entry.runtime_data.homes_and_views():
        if running.subentry_id == subentry_id:
            return ServiceTarget(entry=entry, coordinator=running.coordinator)
    subentry = entry.subentries.get(subentry_id or "")
    if subentry and subentry.subentry_type == SUBENTRY_TYPE_BATTERY and (home := home_config_of_view(entry, subentry)):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="battery_instead_of_home",
            translation_placeholders={"battery": subentry.title, "home": home.title},
        )
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="device_not_set_up")


def resolve_service_target(hass: HomeAssistant, device_id: str = "") -> ServiceTarget:
    """
    Resolve what a service call operates on.

    Homes and time-travel views are both addressed by their device, because that is what a user sees and picks;
    subentry IDs are internal. A call for a view is answered with the view's clock, its coordinator (and with it its
    interval pool) and its coordinator data.

    Args:
        hass: Home Assistant instance.
        device_id: Device ID of a home or a time-travel view, or empty for the only home.

    Returns:
        The resolved ServiceTarget.

    Raises:
        ServiceValidationError: If the device is not one of this integration or its home or view is not
            running, or if no device is given and there is not exactly one home.

    """
    if not device_id:
        return _only_home(hass)

    device, owner = dr.async_get_device_and_config_entry_for_domain(
        hass, device_id, domain=DOMAIN, include_child_devices=False
    )
    if device is None or owner is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_device")

    return _running_target(resolve_account(hass, owner.entry_id), device.config_subentry_id)


def raise_token_rejected(hass: HomeAssistant, entry: ConfigEntry, err: Exception) -> NoReturn:
    """Start reauth for the entry and tell the caller of the action that the price source rejected the credentials."""
    entry.async_start_reauth(hass)
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="invalid_access_token",
        translation_placeholders={"provider": source_name(get_provider(entry), hass.config.language or "en")},
    ) from err


PRICE_TYPE_CONSUMPTION = "consumption"
PRICE_TYPE_FEED_IN = "feed_in"
PRICE_TYPES = (PRICE_TYPE_CONSUMPTION, PRICE_TYPE_FEED_IN)


def validate_price_type(
    coordinator: ElectricityPricesDataUpdateCoordinator, price_type: str, *price_levels: str | None
) -> None:
    """
    Check that the home has the price an action asks for.

    Raises:
        ServiceValidationError: If the home has no feed-in price, or a price level is to filter one. Levels compare what
            the household pays with its average, which says nothing about a price around zero.

    """
    if price_type != PRICE_TYPE_FEED_IN:
        return
    if coordinator.home_config.feed_in_model is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_feed_in_price")
    if any(price_levels):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="feed_in_without_levels")


def validate_include_forecast(
    coordinator: ElectricityPricesDataUpdateCoordinator, include_forecast: bool, *price_levels: str | None
) -> None:
    """
    Check that the home can answer a call that asks for the price forecast.

    Raises:
        ServiceValidationError: If the home has no price forecast, or a price level is to filter it. Forecasts have
            no levels.

    """
    if not include_forecast:
        return
    if coordinator.view is not None or coordinator.home_config.forecast_server is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_price_forecast")
    if any(price_levels):
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="forecast_without_levels")


def forecast_response_fields(include_forecast: bool, intervals: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Return what a response says about the forecast, if the caller asked for one.

    Args:
        include_forecast: Whether the caller asked for it.
        intervals: The intervals the result consists of.

    """
    if not include_forecast:
        return {}
    return {
        "based_on_forecast": any(interval.get("forecast") for interval in intervals),
        "attribution": FORECAST_SOURCE.data_credit,
    }


def _forecast_intervals(
    coordinator: ElectricityPricesDataUpdateCoordinator, start_time: datetime, end_time: datetime
) -> list[dict[str, Any]]:
    """Return the forecast intervals that start within a range, in the form of the interval pool."""
    return [
        {**interval, "startsAt": interval["startsAt"].isoformat()}
        for interval in coordinator.price_forecast
        if dt_util.as_utc(start_time) <= dt_util.as_utc(interval["startsAt"]) < dt_util.as_utc(end_time)
    ]


def _as_quarter_hours(intervals: list[dict[str, Any]], start: datetime, end: datetime) -> list[dict[str, Any]]:
    """Return the quarter hours from start to end, with hourly prices from before the change split into four."""
    moments = [datetime.fromisoformat(interval["startsAt"]) for interval in intervals]
    known = {dt_util.as_utc(moment) for moment in moments}
    first, last = dt_util.as_utc(start), dt_util.as_utc(end)
    result: list[dict[str, Any]] = []
    for interval, moment in zip(intervals, moments, strict=True):
        quarters = [shift_real_time(moment, timedelta(minutes=15 * index)) for index in range(4)]
        is_hourly = (
            quarters[0].minute == 0
            and dt_util.as_utc(moment) < RESOLUTION_CHANGE_DATETIME
            and not any(dt_util.as_utc(quarter) in known for quarter in quarters[1:])
        )
        result.extend(
            {**interval, "startsAt": quarter.isoformat()}
            for quarter in (quarters if is_hourly else quarters[:1])
            if first <= dt_util.as_utc(quarter) < last
        )
    return result


def comparison_intervals(
    price_info: list[dict[str, Any]], result_intervals: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """
    Return what a result is compared with: published prices only, unless the result itself is predicted.

    So a response whose `based_on_forecast` is false holds no number that rests on a forecast.
    """
    if any(interval.get("forecast") for interval in result_intervals):
        return price_info
    return [interval for interval in price_info if not interval.get("forecast")]


async def async_fetch_service_intervals(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    *,
    start_time: datetime,
    end_time: datetime,
    service_label: str,
    price_type: str = PRICE_TYPE_CONSUMPTION,
    include_forecast: bool = False,
    quarter_hours: bool = True,
) -> tuple[list[dict[str, Any]], bool]:
    """
    Fetch price intervals for a service request resiliently.

    Shared, resilient wrapper around the coordinator's interval pool used by every
    price-query service. It guarantees two things the raw pool call does not:

    1. Sensor isolation: the coordinator's service fetch never flips the pool's
       degraded-state flags (which govern sensor availability). A failing or
       succeeding service fetch therefore has zero effect on sensor health.
    2. Graceful failure: on a transient API/data error the helper returns
       ([], False) instead of raising, so the service can still return a well-formed
       response (possibly with empty contents) for automations to consume.

    A rejected token starts the entry's reauth flow and fails the call.

    Args:
        coordinator: The coordinator of the target - the home's or a time-travel view's.
        start_time: Start of range (inclusive, timezone-aware).
        end_time: End of range (exclusive, timezone-aware).
        service_label: Human-readable service name for logging.
        price_type: Which price `total` is to hold, see `validate_price_type()`.
        include_forecast: Add the forecast after the published prices, and say of each interval whether it is one.
            The caller checks with `validate_include_forecast()` that the home has one.
        quarter_hours: Return hourly prices, as they were before October 2025, as quarter hours, which every search
            counts in.

    Returns:
        Tuple of (intervals, fetch_ok):
        - intervals: Price intervals for the range. Empty list on failure.
        - fetch_ok: True if the data was available, False if an API error
          prevented fetching the requested (uncached) range.

    Raises:
        HomeAssistantError: If the price source rejected the credentials; a reauth flow is started.

    """
    if dt_util.as_utc(start_time) >= dt_util.as_utc(end_time):
        # Degenerate (empty) range - e.g. "remaining_today" with
        # include_current_interval=False during the final interval of the day, where
        # the search start is advanced onto tomorrow's midnight boundary. The pool
        # rejects such ranges outright; report it as "no data" rather than letting it
        # surface as a (false) API outage.
        _LOGGER.debug(
            "%s: empty search range (%s >= %s) - no intervals to fetch",
            service_label,
            start_time,
            end_time,
        )
        return [], True

    fetch_end = end_time
    if include_forecast and (published := published_until((coordinator.data or {}).get("priceInfo") or [])):
        # The forecast covers the rest; asking the source for prices it has not published could only fail the call
        fetch_end = min(end_time, published.astimezone(start_time.tzinfo), key=dt_util.as_utc)

    try:
        intervals: list[dict[str, Any]] = []
        if dt_util.as_utc(start_time) < dt_util.as_utc(fetch_end):
            # The hour a range starts in belongs to it, also when it has one price
            hourly = quarter_hours and dt_util.as_utc(start_time) < RESOLUTION_CHANGE_DATETIME
            fetch_start = start_time.replace(minute=0, second=0, microsecond=0) if hourly else start_time
            intervals, _api_called = await coordinator.async_get_intervals(fetch_start, fetch_end)
            if hourly:
                intervals = _as_quarter_hours(intervals, start_time, fetch_end)
            # Which service sent a price is for diagnostics, not part of a response
            intervals = [{key: value for key, value in each.items() if key != "delivered_by"} for each in intervals]
    except ElectricityPricesApiClientAuthenticationError as err:
        raise_token_rejected(coordinator.hass, coordinator.config_entry, err)
    except ElectricityPricesApiClientTransientError as err:
        _LOGGER.warning(
            "%s: price data unavailable (%s) - returning empty result so sensors stay unaffected",
            service_label,
            err,
        )
        return [], False
    if include_forecast:
        intervals = [{**interval, "forecast": False} for interval in intervals]
        intervals += _forecast_intervals(coordinator, start_time, end_time)
    if price_type == PRICE_TYPE_FEED_IN:
        intervals = [
            {"startsAt": interval["startsAt"], "total": interval["feed_in"]}
            | ({"forecast": interval["forecast"]} if include_forecast else {})
            for interval in intervals
            if interval.get("feed_in") is not None
        ]
    return intervals, True


def resolve_home_timezone(coordinator: ElectricityPricesDataUpdateCoordinator) -> str:
    """Return the name of the home's time zone."""
    home = coordinator.home
    if home is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="user_data_not_available",
        )
    if not home.timezone:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="timezone_not_found",
            translation_placeholders={
                "provider": source_name(
                    get_provider(coordinator.config_entry), coordinator.hass.config.language or "en"
                )
            },
        )
    return home.timezone


def localize_to_home_tz(dt_value: datetime, home_tz: ZoneInfo) -> datetime:
    """
    Localize a datetime to the home timezone.

    Handles the critical two-step process:
    1. GUI naive datetime → localize to HA server timezone
    2. Convert from HA timezone to home timezone
    """
    if dt_value.tzinfo is None:
        dt_value = dt_util.as_local(dt_value)
    return dt_value.astimezone(home_tz)


def calculate_end_of_tomorrow(home_tz: ZoneInfo, now: datetime) -> datetime:
    """Calculate end of tomorrow in home timezone.

    Args:
        home_tz: Home timezone.
        now: The moment to count "tomorrow" from: the clock of the home or view the call targets.

    """
    now_home = now.astimezone(home_tz)
    tomorrow = (now_home + timedelta(days=1)).date()
    # End of tomorrow = midnight at start of day after tomorrow
    return now_home.replace(
        year=tomorrow.year,
        month=tomorrow.month,
        day=tomorrow.day,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    ) + timedelta(days=1)


def interval_end(start: datetime) -> datetime:
    """Return the end of the interval starting at `start`, stepped in UTC through the repeated hour."""
    return shift_real_time(start, timedelta(minutes=INTERVAL_MINUTES))


def floor_to_quarter_hour(dt_value: datetime) -> datetime:
    """Floor a datetime to the current quarter-hour boundary."""
    return dt_value.replace(minute=(dt_value.minute // INTERVAL_MINUTES) * INTERVAL_MINUTES, second=0, microsecond=0)


def ceil_to_quarter_hour(dt_value: datetime) -> datetime:
    """Round dt_value up to a quarter-hour boundary, leaving boundaries untouched.

    Use for a point in time the caller named explicitly (an absolute datetime, a
    time-of-day, or an offset from now). A named point that already sits on a
    boundary starts an interval rather than interrupting one, so it is kept as-is;
    anything in between advances to the next boundary.
    """
    floored = floor_to_quarter_hour(dt_value)
    return floored if floored == dt_value else interval_end(floored)


def ceil_to_next_quarter_hour(dt_value: datetime) -> datetime:
    """Return the start of the next quarter-hour interval after dt_value.

    Always advances past the interval that contains dt_value, even when
    dt_value falls exactly on a boundary. Use for ``now`` itself: the interval
    containing the present moment is running, and one that starts exactly now is
    the current interval too - both are skipped by include_current_interval=False.

    Aligning matters beyond semantics. The pool resolves a range by stepping from
    the start in quarter-hour increments and looking each timestamp up verbatim in
    an index keyed on :00/:15/:30/:45, so a raw ``now`` like ``14:47:00.167996``
    matches nothing at all and yields no intervals.
    """
    return interval_end(floor_to_quarter_hour(dt_value))


def _resolve_time_with_day_offset(
    time_value: dt_time,
    day_offset: int,
    home_tz: ZoneInfo,
    now: datetime,
) -> datetime:
    """Resolve a time-of-day + day offset to a full datetime in home timezone."""
    now_home = now.astimezone(home_tz)
    target_date = (now_home + timedelta(days=day_offset)).date()
    return datetime(
        year=target_date.year,
        month=target_date.month,
        day=target_date.day,
        hour=time_value.hour,
        minute=time_value.minute,
        second=time_value.second,
        tzinfo=home_tz,
    )


def _resolve_scope(
    scope: str,
    now: datetime,
    _home_tz: ZoneInfo,
    *,
    include_current: bool,
) -> tuple[datetime, datetime]:
    """
    Convert a search_scope shorthand into explicit start/end datetimes.

    Args:
        scope: One of "today", "tomorrow", "remaining_today", "next_24h", "next_48h"
        now: Current datetime in home timezone
        home_tz: Home timezone for date calculations

    Returns:
        Tuple of (start, end) datetimes in home timezone, both on the quarter-hour
        grid. Day boundaries are aligned already; the rolling next_24h/next_48h ends
        are ceiled to cover the whole interval the horizon falls inside.

    """
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow_start = today_start + timedelta(days=1)
    day_after_start = today_start + timedelta(days=2)

    rolling_start = floor_to_quarter_hour(now) if include_current else ceil_to_next_quarter_hour(now)

    if scope == "today":
        return today_start, tomorrow_start
    if scope == "tomorrow":
        return tomorrow_start, day_after_start
    if scope == "remaining_today":
        return rolling_start, tomorrow_start
    if scope == "next_24h":
        return rolling_start, ceil_to_quarter_hour(shift_real_time(now, timedelta(hours=24)))
    if scope == "next_48h":
        return rolling_start, ceil_to_quarter_hour(shift_real_time(now, timedelta(hours=48)))

    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="invalid_search_scope",
    )


def filter_intervals_by_price_level(
    intervals: list[dict[str, Any]],
    min_price_level: str | None,
    max_price_level: str | None,
) -> list[dict[str, Any]]:
    """
    Filter intervals by price level.

    Keeps only intervals whose 'level' field is within the requested range.
    If an interval has no 'level' field it is kept (avoids silently dropping data on API changes).

    Args:
        intervals: Price interval dicts with optional 'level' key
        min_price_level: Lower bound level (inclusive), e.g. "CHEAP"
        max_price_level: Upper bound level (inclusive), e.g. "NORMAL"

    Returns:
        Filtered list; same list reference if no filter is active

    """
    if min_price_level is None and max_price_level is None:
        return intervals

    min_rank = _PRICE_LEVEL_RANK.get(min_price_level.upper(), 0) if min_price_level else 0
    max_rank = (
        _PRICE_LEVEL_RANK.get(max_price_level.upper(), len(PRICE_LEVEL_ORDER) - 1)
        if max_price_level
        else len(PRICE_LEVEL_ORDER) - 1
    )

    result = []
    for iv in intervals:
        level = iv.get("level")
        if level is None:
            result.append(iv)
            continue
        rank = _PRICE_LEVEL_RANK.get(str(level).upper())
        if rank is None:
            result.append(iv)
            continue
        if min_rank <= rank <= max_rank:
            result.append(iv)
    return result


def build_rating_lookup(coordinator_data: dict[str, Any]) -> dict[str, str | None]:
    """
    Build a startsAt → rating_level lookup from enriched coordinator data.

    The coordinator's priceInfo contains rating_level (LOW/NORMAL/HIGH) computed
    from trailing 24h averages with hysteresis. Pool intervals lack this field,
    so this lookup allows annotating service responses with rating_level.

    Args:
        coordinator_data: coordinator.data dict with enriched priceInfo

    Returns:
        Dict mapping startsAt ISO string to lowercase rating_level (or None)

    """
    lookup: dict[str, str | None] = {}
    for iv in coordinator_data.get("priceInfo", []):
        starts_at = iv.get("startsAt")
        rating = iv.get("rating_level")
        if starts_at:
            lookup[starts_at] = rating.lower() if isinstance(rating, str) else None
    return lookup


def build_response_interval(
    iv: dict[str, Any],
    unit_factor: int,
    rating_lookup: dict[str, str | None],
) -> dict[str, Any]:
    """
    Build an enriched interval dict for service responses.

    Converts a raw pool interval into a companion-friendly format with
    ends_at, level, and rating_level fields.

    Args:
        iv: Raw interval dict from pool (startsAt, total, level, ...)
        unit_factor: Price unit multiplier (1 for base unit, 100 for cents, etc.)
        rating_lookup: startsAt → rating_level mapping from coordinator data

    Returns:
        Enriched interval dict for service response

    """
    starts_at = iv["startsAt"]
    ends_at = interval_end(datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at).isoformat()

    result = {
        "starts_at": starts_at,
        "ends_at": ends_at,
        "price": round(iv["total"] * unit_factor, 4),
        "level": (iv.get("level") or "").lower() or None,
        "rating_level": rating_lookup.get(starts_at),
    }
    if "forecast" in iv:
        result["forecast"] = iv["forecast"]
    return result


def price_coverage(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    intervals: list[dict[str, Any]],
    *,
    search_end: datetime,
    deadline: datetime | None,
    minutes: int | None,
) -> dict[str, Any]:
    """
    Return what every action that searches a range says about how far it could look.

    Asked before tomorrow's prices are published, the best of what is known is not the best there will be, which the
    caller has to be able to tell. Predicted prices never count as known.

    Args:
        coordinator: The coordinator of the target.
        intervals: The prices the search was made in, in the order of time.
        search_end: Where the range asked for ends.
        deadline: By when the job has to be done, None if the caller set no deadline.
        minutes: How long the job takes, None if nothing was found to say it by.

    """
    published = [interval for interval in intervals if not interval.get("forecast")]
    ends = [published_until(published), published_until((coordinator.data or {}).get("priceInfo") or [])]
    known = max((end for end in ends if end is not None), default=None)
    latest = shift_real_time(deadline, -timedelta(minutes=minutes)) if deadline and minutes else None
    # So a caller asks for the forecast only where it can say something about the whole range
    predicted = published_until(getattr(coordinator, "price_forecast", []))
    return {
        "prices_known_until": known.astimezone(search_end.tzinfo).isoformat() if known else None,
        "search_range_covered": known is not None and known >= dt_util.as_utc(search_end),
        "forecast_covers_range": predicted is not None and predicted >= dt_util.as_utc(search_end),
        "latest_start": latest.isoformat() if latest else None,
    }


def resolve_search_range(
    call_data: dict[str, Any],
    now: datetime,
    home_tz: ZoneInfo,
) -> tuple[datetime, datetime]:
    """
    Resolve search start/end from scope shorthand, explicit datetime, time+offset, or defaults.

    Priority (highest to lowest):
    0. search_scope shorthand (today, tomorrow, remaining_today, next_24h, next_48h)
    1. Explicit datetime (search_start / search_end)
    2. Time-of-day + day offset (search_start_time + search_start_day_offset)
    3. Minutes offset (search_start_offset_minutes / search_end_offset_minutes)
    4. Default (now for start, end of tomorrow for end)

    Whichever branch applies, both boundaries are snapped onto the quarter-hour grid
    the interval pool is indexed by. The start must be aligned for correctness - the
    pool steps from it in quarter-hour increments and looks each timestamp up
    verbatim, so an off-grid start matches nothing and yields no data at all. It
    rounds in the direction include_current_interval asks for. The end rounds up,
    which is a no-op in terms of intervals searched and merely reports the range that
    was really covered.

    Calls validate_search_params() first to check for conflicting combinations.
    """
    validate_search_params(call_data)
    include_current = call_data.get("include_current_interval", True)

    # Priority 0: search_scope shorthand
    if "search_scope" in call_data:
        return _resolve_scope(call_data["search_scope"], now, home_tz, include_current=include_current)

    # --- Resolve start ---
    # Every branch snaps to the grid. The `now` default is the only one that must
    # also skip an interval starting exactly at the reference point, so it is the
    # only user of ceil_to_next_quarter_hour; a start the caller named is not
    # "current" just because it happens to sit on a boundary.
    if "search_start" in call_data:
        raw_start = localize_to_home_tz(call_data["search_start"], home_tz)
        search_start = floor_to_quarter_hour(raw_start) if include_current else ceil_to_quarter_hour(raw_start)
    elif "search_start_time" in call_data:
        day_offset = call_data.get("search_start_day_offset", 0)
        raw_start = _resolve_time_with_day_offset(call_data["search_start_time"], day_offset, home_tz, now)
        search_start = floor_to_quarter_hour(raw_start) if include_current else ceil_to_quarter_hour(raw_start)
    elif "search_start_offset_minutes" in call_data:
        raw_start = shift_real_time(now, timedelta(minutes=call_data["search_start_offset_minutes"]))
        search_start = floor_to_quarter_hour(raw_start) if include_current else ceil_to_quarter_hour(raw_start)
    else:
        raw_start = now
        search_start = floor_to_quarter_hour(now) if include_current else ceil_to_next_quarter_hour(now)

    # --- Resolve end ---
    if "search_end" in call_data:
        raw_end = localize_to_home_tz(call_data["search_end"], home_tz)
    elif "search_end_time" in call_data:
        day_offset = call_data.get("search_end_day_offset", 0)
        raw_end = _resolve_time_with_day_offset(call_data["search_end_time"], day_offset, home_tz, now)
    elif "search_end_offset_minutes" in call_data:
        raw_end = shift_real_time(now, timedelta(minutes=call_data["search_end_offset_minutes"]))
    else:
        raw_end = calculate_end_of_tomorrow(home_tz, now)

    # Validate on the values the caller actually asked for. Snapping can still shrink
    # a range below one interval, and that is "no window fits", not a bad request.
    if dt_util.as_utc(raw_end) <= dt_util.as_utc(raw_start):
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="end_before_start",
            translation_placeholders={
                "search_start": raw_start.strftime("%Y-%m-%d %H:%M %z"),
                "search_end": raw_end.strftime("%Y-%m-%d %H:%M %z"),
            },
        )

    # The end rounds up: the pool takes startsAt < end, so an off-grid end already
    # admits the interval it falls inside. Ceiling changes nothing about which
    # intervals are searched, it just reports the range that was actually covered.
    # Deadlines are the exception and are floored in apply_must_finish_by().
    return search_start, ceil_to_quarter_hour(raw_end)


def smooth_service_intervals(
    intervals: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Apply outlier smoothing to price intervals for service window finding.

    Reuses the period system's outlier filtering with a fixed flexibility
    percentage. Smoothed intervals are used for window FINDING only —
    original prices should be restored for response reporting.

    Args:
        intervals: Price intervals to smooth.

    Returns:
        New list of intervals with spike prices smoothed.
        Smoothed intervals have '_original_price' preserving the real price.

    """
    return filter_price_outliers(intervals)


def search_attempts(
    intervals: list[dict[str, Any]], *, smooth_outliers: bool, min_distance_from_avg: float | None
) -> list[list[dict[str, Any]]]:
    """
    Return the intervals to search one after the other until a selection keeps its distance from the average.

    The distance counts real prices, so a selection found with smoothed prices can miss it although another one
    keeps it. The best selection at real prices keeps it if any does.
    """
    if not smooth_outliers or not intervals:
        return [intervals]
    smoothed = smooth_service_intervals(intervals)
    return [smoothed] if min_distance_from_avg is None else [smoothed, intervals]


def selection_keeps_distance(
    selection: list[dict[str, Any]],
    price_info: list[dict[str, Any]],
    min_distance_from_avg: float | None,
    *,
    reverse: bool,
    power_profile: list[int] | None = None,
    mean: float | None = None,
) -> bool:
    """
    Return whether the mean of the selection is far enough from the average of the range, or no distance is asked.

    With a power profile the mean is weighted by consumption. Pass it only where it decides the selection as
    well: then the best selection is also the one farthest from the average. The same goes for `mean`, what a kWh
    costs in the selection where that is not its price.
    """
    if min_distance_from_avg is None or not selection:
        return True
    range_avg = calculate_search_range_avg(comparison_intervals(price_info, selection))
    if range_avg is None:
        return True
    weights = power_profile or [1] * len(selection)
    if mean is None:
        priced = zip(selection, weights, strict=True)
        mean = sum(float(each["total"]) * weight for each, weight in priced) / sum(weights)
    return check_min_distance_from_avg(mean, range_avg, min_distance_from_avg, reverse=reverse)


def restore_original_prices(intervals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Restore original prices on intervals that were smoothed.

    After using smoothed intervals for window finding, call this to get
    intervals with true prices for response reporting.

    Args:
        intervals: Intervals possibly containing '_original_price' from smoothing.

    Returns:
        New list of intervals with original prices restored and smoothing
        metadata removed.

    """
    result = []
    for iv in intervals:
        if "_original_price" in iv:
            restored = {k: v for k, v in iv.items() if k not in ("_smoothed", "_original_price")}
            restored["total"] = iv["_original_price"]
            result.append(restored)
        else:
            result.append(iv)
    return result


def calculate_search_range_avg(intervals: list[dict[str, Any]]) -> float | None:
    """
    Calculate average price across all intervals in the search range.

    Used as reference for min_distance_from_avg validation.

    Args:
        intervals: All price intervals in the search range (unfiltered).

    Returns:
        Average price in base currency unit, or None if no intervals.

    """
    if not intervals:
        return None
    return sum(iv["total"] for iv in intervals) / len(intervals)


def check_min_distance_from_avg(
    window_mean_base: float,
    range_avg: float,
    min_distance_pct: float,
    *,
    reverse: bool,
) -> bool:
    """
    Check if window mean price meets the minimum distance from range average.

    For cheapest searches: window mean must be at least X% BELOW range average.
    For most expensive searches: window mean must be at least X% ABOVE range average.

    CRITICAL: Uses abs(range_avg) to scale the distance so the direction of the
    threshold shift is always correct, even when range_avg is negative (prices
    can go negative during grid oversupply). Multiplying a negative
    range_avg directly by (1 ± ratio) flips the intended direction (e.g. avg *
    1.05 makes a negative average MORE negative, i.e. cheaper, which is the
    wrong direction for a "most expensive" threshold). This mirrors the
    abs()-based normalization already used for the period system's
    min_distance_from_avg handling (see logic/period_handlers/level_filtering.py).

    Args:
        window_mean_base: Window mean price in BASE currency (not display unit).
        range_avg: Search range average price in BASE currency.
        min_distance_pct: Required distance as percentage (e.g. 5.0 = 5%).
        reverse: True for most-expensive searches.

    Returns:
        True if the window passes the distance check.

    """
    if range_avg == 0:
        return True  # Cannot calculate percentage difference from zero

    distance_ratio = min_distance_pct / 100
    distance_amount = abs(range_avg) * distance_ratio
    if reverse:
        # Most expensive: window mean must be >= avg + distance
        threshold = range_avg + distance_amount
        return window_mean_base >= threshold
    # Cheapest: window mean must be <= avg - distance
    threshold = range_avg - distance_amount
    return window_mean_base <= threshold
