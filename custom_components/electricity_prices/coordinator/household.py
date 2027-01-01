"""
Reading the Energy dashboard of Home Assistant: what the house consumed, and what its sun will bring.

Home Assistant has one dashboard, for the house it is in, so what is read is kept once and shared by everybody who asks.
An installation with several homes has to say which of them that house is (`uses_dashboard`); the others only have
their fixed consumption, because the meters of one house say nothing about another.

What of Home Assistant this stands on:

- `energy.async_get_manager()`, which the component offers to others. The form of the preferences is its own matter, so
  whatever is not as expected counts as missing. Home Assistant 2027.1 changed it, and both forms are read (see
  `_sources_by_kind`).
- `async_get_solar_forecast()` in the `energy` platform of an integration, the documented way to offer a forecast. The
  function that collects these platforms belongs to the websocket API of the dashboard and is not used.
- `statistics_during_period()` of the recorder, which many integrations use though it is not documented for them. The
  documented stand-in is the websocket command `recorder/statistics_during_period`.
"""

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.household import (
    Meters,
    Problem,
    ProblemKind,
    build_consumption_profile,
    build_household,
    parse_forecast,
    quarter_hours_between,
)
from homeassistant.core import callback
from homeassistant.helpers.start import async_at_started
from homeassistant.loader import IntegrationNotFound, async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

if TYPE_CHECKING:
    from custom_components.electricity_prices.logic.household import Household, MeterReadings, SolarForecast
    from custom_components.electricity_prices.logic.household.consumption import ConsumptionProfile
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Long enough for four weekends, short enough to follow the seasons
HISTORY = timedelta(weeks=4)
# How far back to look for a meter that has no values when these weeks begin, to tell a pause from a new one
KNOWN_BEFORE = timedelta(days=365)
# An ordinary day changes slowly
PROFILE_MAX_AGE = timedelta(hours=24)
# After an attempt without a result, such as before the recorder has any statistics
PROFILE_RETRY = timedelta(hours=1)
# The integrations ask their services on their own; this only keeps many homes from asking them all at once
FORECAST_MAX_AGE = timedelta(minutes=30)
# After an attempt without an answer, such as before the integration is loaded; doubles up to the maximum age
FORECAST_RETRY = timedelta(minutes=1)
FORECAST_TIMEOUT = 30  # seconds
# From when on an answer that stands in for a later one is named as old
FORECAST_OUTDATED = timedelta(hours=6)

_ENERGY = "energy"
_RECORDER = "recorder"
# What the sources of electricity are called from Home Assistant 2027.1 on, and what they were called before
_KINDS = {"meter": "grid", "production": "solar", "storage": "battery", "home": "home"}
_CHARGE = ("stat_energy_from_grid", "stat_energy_from_solar")
_DISCHARGE = ("stat_energy_to_home", "stat_energy_to_grid")


@dataclass(frozen=True, slots=True)
class ElectricityPricesDashboard:
    """What the Energy dashboard names."""

    meters: Meters
    forecasts: tuple[str, ...]
    """The config entries of the forecasts, each once."""
    problems: tuple[Problem, ...] = ()


@dataclass(slots=True)
class _Kept[T]:
    """An answer and when it was given."""

    value: T
    at: datetime

    def is_older_than(self, age: timedelta) -> bool:
        """Return whether it is too old."""
        return dt_util.utcnow() - self.at >= age


@dataclass(frozen=True, slots=True)
class _Attempt:
    """When a forecast was asked for, and how many times in a row there was no answer."""

    at: datetime
    failures: int

    @property
    def due_at(self) -> datetime:
        """Return when it is time to ask again."""
        pause = FORECAST_MAX_AGE
        if self.failures:
            # Bounded, as a forecast that is gone for good fails without end
            pause = min(pause, FORECAST_RETRY * 2 ** min(self.failures - 1, 10))
        return self.at + pause


class ElectricityPricesHousehold:
    """The house Home Assistant is in, for everybody who plans with it."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Know nothing yet; everything is read when somebody asks."""
        self._hass = hass
        self._lock = asyncio.Lock()
        self._profiles: dict[tuple[Meters, bool], _Kept[ConsumptionProfile]] = {}
        self._forecasts: dict[str, _Kept[SolarForecast]] = {}
        self._attempts: dict[str, _Attempt] = {}
        async_at_started(hass, self._async_forget_failures)

    @callback
    def _async_forget_failures(self, _hass: HomeAssistant) -> None:
        """Ask at once again for what was not ready while Home Assistant started."""
        self._attempts = {entry_id: attempt for entry_id, attempt in self._attempts.items() if not attempt.failures}

    @property
    def forecast_retry_at(self) -> datetime | None:
        """Return when a forecast that gave no answer is asked for again at the earliest, None if all of them did."""
        return min((attempt.due_at for attempt in self._attempts.values() if attempt.failures), default=None)

    async def async_get(
        self,
        until: datetime,
        *,
        uses_dashboard: bool = True,
        fixed_consumption_w: float | None = None,
        has_battery: bool = False,
    ) -> Household:
        """
        Return what to expect from now on, for every quarter hour from the running one.

        Args:
            until: The end, such as that of the known prices.
            uses_dashboard: Whether the home is the house of the Energy dashboard.
            fixed_consumption_w: The mean consumption to use where the dashboard does not tell it.
            has_battery: Whether the home has a battery, which the dashboard should then know.

        """
        starts = quarter_hours_between(dt_util.utcnow(), until)
        zone = dt_util.get_default_time_zone()
        if not uses_dashboard:
            return build_household(starts, zone, fixed_consumption_w=fixed_consumption_w)
        # Who asks while another does, waits for the same answers
        async with self._lock:
            dashboard = await self._async_read_dashboard()
            if dashboard is None:
                problems = (Problem(ProblemKind.NO_DASHBOARD),)
                return build_household(starts, zone, fixed_consumption_w=fixed_consumption_w, problems=problems)
            profile = await self._async_get_profile(dashboard.meters, has_battery=has_battery)
            forecasts, unavailable = await self._async_get_forecasts(dashboard.forecasts)
        return build_household(
            starts,
            zone,
            profile=profile,
            fixed_consumption_w=fixed_consumption_w,
            forecasts=forecasts,
            problems=(*dashboard.problems, *unavailable),
            has_battery=has_battery or bool(dashboard.meters.battery_charge or dashboard.meters.battery_discharge),
        )

    async def _async_read_dashboard(self) -> ElectricityPricesDashboard | None:
        """Return what the dashboard names, or None without one."""
        sources = await _async_get_preferences(self._hass)
        return read_dashboard(sources) if sources else None

    async def _async_get_profile(self, meters: Meters, *, has_battery: bool) -> ConsumptionProfile:
        """Return an ordinary day, from the statistics if the last one is too old or the meters are others."""
        key = (meters, has_battery)
        kept = self._profiles.get(key)
        if kept is None or kept.is_older_than(PROFILE_MAX_AGE if kept.value else PROFILE_RETRY):
            kept = _Kept(await self._async_learn_profile(meters, has_battery=has_battery), dt_util.utcnow())
            # Only what the dashboard names now is of use
            self._profiles = {other: value for other, value in self._profiles.items() if other[0] == meters}
            self._profiles[key] = kept
        return kept.value

    async def _async_learn_profile(self, meters: Meters, *, has_battery: bool) -> ConsumptionProfile:
        """Read the statistics and work an ordinary day out, both in a thread of the recorder."""
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415 - Only where it is loaded

        end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        zone = dt_util.get_default_time_zone()

        def learn() -> ConsumptionProfile:
            start = end - HISTORY
            readings, known_before = _read_statistics(self._hass, meters.all, start, end) if meters.all else ({}, set())
            return build_consumption_profile(
                meters, readings, zone, start=start, end=end, known_before=known_before, has_battery=has_battery
            )

        return await get_instance(self._hass).async_add_executor_job(learn)

    async def _async_get_forecasts(self, entry_ids: tuple[str, ...]) -> tuple[list[SolarForecast], list[Problem]]:
        """
        Return the forecasts, and which gave no answer lately.

        The last answer stays as long as it says anything about the time ahead: an old forecast is better than none.
        """
        now = dt_util.utcnow()
        due = [
            entry_id
            for entry_id in entry_ids
            if (attempt := self._attempts.get(entry_id)) is None or attempt.due_at <= now
        ]
        answers = await asyncio.gather(*(self._async_ask_forecast(entry_id) for entry_id in due))
        attempts = {entry_id: attempt for entry_id, attempt in self._attempts.items() if entry_id in entry_ids}
        for entry_id, answer in zip(due, answers, strict=True):
            failures = attempts[entry_id].failures if entry_id in attempts else 0
            attempts[entry_id] = _Attempt(now, 0 if answer else failures + 1)
            if answer:
                self._forecasts[entry_id] = _Kept(answer, now)
        self._attempts = attempts
        self._forecasts = {
            entry_id: kept
            for entry_id, kept in self._forecasts.items()
            if entry_id in entry_ids and kept.value.known_until > now
        }
        problems = [
            Problem(ProblemKind.FORECAST_OUTDATED if kept else ProblemKind.FORECAST_UNAVAILABLE, entry_id)
            for entry_id in entry_ids
            if (kept := self._forecasts.get(entry_id)) is None or kept.is_older_than(FORECAST_OUTDATED)
        ]
        return [kept.value for kept in self._forecasts.values()], problems

    async def _async_ask_forecast(self, entry_id: str) -> SolarForecast | None:
        """Return what one integration forecasts, or None if it does not."""
        if (entry := self._hass.config_entries.async_get_entry(entry_id)) is None:
            return None
        try:
            integration = await async_get_integration(self._hass, entry.domain)
            platform = await integration.async_get_platform(_ENERGY)
            async with asyncio.timeout(FORECAST_TIMEOUT):
                answer = await platform.async_get_solar_forecast(self._hass, entry_id)
            return parse_forecast(answer["wh_hours"], dt_util.get_default_time_zone()) if answer else None
        except ImportError, IntegrationNotFound:
            _LOGGER.debug("%s offers no solar forecast", entry.domain)
        except Exception:
            # The code of others, whose failure must not take the planning along
            _LOGGER.exception("The solar forecast of %s failed", entry.domain)
        return None


_HOUSEHOLD: HassKey[ElectricityPricesHousehold] = HassKey(f"{DOMAIN}_household")


@callback
def async_get_household(hass: HomeAssistant) -> ElectricityPricesHousehold:
    """Return the house Home Assistant is in, the same for every home."""
    if _HOUSEHOLD not in hass.data:
        hass.data[_HOUSEHOLD] = ElectricityPricesHousehold(hass)
    return hass.data[_HOUSEHOLD]


async def _async_get_preferences(hass: HomeAssistant) -> list[Any]:
    """Return the sources of the dashboard as Home Assistant keeps them, none without a dashboard."""
    if not {_ENERGY, _RECORDER} <= hass.config.components:
        return []
    # Loaded already, as both components are; without them their requirements may not be installed
    from homeassistant.components.energy import async_get_manager  # noqa: PLC0415 - See above

    preferences = (await async_get_manager(hass)).data
    if not isinstance(preferences, Mapping):
        return []
    # `sources` from 2027.1 on, `energy_sources` before
    return preferences.get("sources", preferences.get("energy_sources")) or []


async def async_read_sources(hass: HomeAssistant) -> dict[str, list[Mapping[str, Any]]]:
    """Return the sources of electricity in the dashboard as grid, solar, battery and home."""
    return _sources_by_kind(await _async_get_preferences(hass))


def _sources_by_kind(sources: list[Any]) -> dict[str, list[Mapping[str, Any]]]:
    """
    Return the sources of electricity as grid, solar, battery and home, from either form of the preferences.

    Before Home Assistant 2027.1 the type alone says which it is. Since then a resource says what flows, and the type
    only how it is measured: a gas, water or heat meter is a `meter` as the grid is, so the resource decides first.
    """
    of_kind: dict[str, list[Mapping[str, Any]]] = {kind: [] for kind in _KINDS.values()}
    for source in sources:
        if not isinstance(source, Mapping):
            continue
        kind = str(source.get("type"))
        if "resource" in source:
            kind = _KINDS.get(kind, "") if source["resource"] == "electricity" else ""
        if kind in of_kind:
            of_kind[kind].append(source)
    return of_kind


def read_dashboard(sources: list[Any]) -> ElectricityPricesDashboard:
    """Return the meters and forecasts that the sources of the Energy dashboard name."""
    of_kind = _sources_by_kind(sources)
    grid, solar, battery = (of_kind[kind] for kind in ("grid", "solar", "battery"))

    def named(origin: list[Mapping[str, Any]], *keys: str) -> tuple[str, ...]:
        return tuple(dict.fromkeys(meter for source in origin for key in keys if (meter := source.get(key))))

    def battery_flow(total: str, directions: tuple[str, ...]) -> tuple[str, ...]:
        # A battery is measured in total or per direction
        flows = (named([source], total) or named([source], *directions) for source in battery)
        return tuple(dict.fromkeys(meter for flow in flows for meter in flow))

    houses = named(of_kind["home"], "stat_energy_to")
    forecasts = dict.fromkeys(
        entry_id for source in solar for entry_id in source.get("config_entry_solar_forecast") or ()
    )
    return ElectricityPricesDashboard(
        meters=Meters(
            grid_import=named(grid, "stat_energy_from"),
            grid_export=named(grid, "stat_energy_to"),
            solar=named(solar, "stat_energy_from"),
            battery_discharge=battery_flow("stat_energy_from", _DISCHARGE),
            battery_charge=battery_flow("stat_energy_to", _CHARGE),
            house=houses[0] if houses else None,
        ),
        forecasts=tuple(forecasts),
        problems=tuple(
            Problem(ProblemKind.SUN_WITHOUT_FORECAST, source.get("stat_energy_from"))
            for source in solar
            if not source.get("config_entry_solar_forecast")
        ),
    )


def _read_statistics(
    hass: HomeAssistant, meters: frozenset[str], start: datetime, end: datetime
) -> tuple[MeterReadings, set[str]]:
    """
    Return what the meters counted in each hour, in kWh, and which were there before. Reads the database.

    The statistics take care of meters that start again from 0. The first hour is left out: without an earlier one, it
    holds all that a meter ever counted.
    """
    from homeassistant.components.recorder.statistics import statistics_during_period  # noqa: PLC0415 - As above

    first = start - timedelta(hours=1)
    rows = statistics_during_period(hass, first, end, set(meters), "hour", {"energy": "kWh"}, {"change"})
    late = {meter for meter, hours in rows.items() if hours and hours[0].get("start") != first.timestamp()}
    earlier = statistics_during_period(hass, start - KNOWN_BEFORE, first, late, "month", None, {"sum"}) if late else {}
    readings = {
        meter: {
            datetime.fromtimestamp(began, UTC): change
            for row in hours[1:]
            if (change := row.get("change")) is not None and (began := row.get("start")) is not None
        }
        for meter, hours in rows.items()
    }
    return readings, {meter for meter, hours in earlier.items() if hours}
