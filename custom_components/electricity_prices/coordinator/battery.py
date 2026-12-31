"""
Plan each battery again when something it rests on changes.

That is new prices, each quarter hour, and a state of charge that is well off what the plan expected. The planner runs
in a thread. While the state of charge cannot be read, the last plan stays for a while, after which there is none. One
that has not been reported for hours, although the plan expected it to move, counts as unreadable too.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
import logging
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import CONF_SOC_ENTITY, DOMAIN
from custom_components.electricity_prices.logic.battery import Plan, Quarter, plan_battery
from custom_components.electricity_prices.logic.household import ProblemKind
from custom_components.electricity_prices.utils.battery_config import battery_of, household_arguments, soc_entity_of
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import uses_energy_dashboard
from homeassistant.core import CoreState, callback
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import (
    async_call_later,
    async_track_entity_registry_updated_event,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .household import async_get_household

if TYPE_CHECKING:
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry
    from custom_components.electricity_prices.logic.battery import State
    from custom_components.electricity_prices.logic.household import Household
    from homeassistant.config_entries import ConfigSubentry
    from homeassistant.core import Event, EventStateChangedData, HomeAssistant

    from .core import ElectricityPricesDataUpdateCoordinator

_LOGGER = logging.getLogger(__name__)

# How long the last plan stays while the state of charge cannot be read
SOC_GRACE = timedelta(minutes=30)
# How far the state of charge may be from the plan, in percent points, and how often that leads to a new plan
SOC_DEVIATION = 5.0
DEVIATION_PAUSE = timedelta(minutes=2)
# For how long nothing has to be reported, and how far the plan expected the charge to move meanwhile, in percent
# points, until the state of charge counts as frozen
SOC_FROZEN = timedelta(hours=2)
SOC_CLEAR_CHANGE = 10.0
# How far outside 0 to 100 percent a charge may be read, which some batteries do when empty or full
SOC_TOLERANCE = 1.0
_QUARTER = timedelta(minutes=15)


@dataclass(frozen=True, slots=True)
class ElectricityPricesBatteryPlan:
    """A plan and what it rests on."""

    plan: Plan
    updated_at: datetime
    soc_percent: float
    household: Household
    basis: int
    """What tells the prices and the choice of the Energy dashboard it was made from apart."""
    prices: dict[datetime, tuple[float, float | None]]
    """Price and feed-in price of each quarter hour it covers, by its start in UTC."""

    def index_at(self, moment: datetime) -> int | None:
        """Return the step that runs at a moment, or None once the plan is over."""
        return next((i for i, step in enumerate(self.plan.steps) if step.start <= moment < step.end), None)

    def expected_soc(self, moment: datetime) -> float | None:
        """Return the charge the plan expects at a moment, on the line between what it expects before and after."""
        if (index := self.index_at(moment)) is None:
            return None
        step = self.plan.steps[index]
        since = self.updated_at if index == 0 else step.start
        before = self.soc_percent if index == 0 else self.plan.steps[index - 1].soc_percent
        length = (step.end - since).total_seconds()
        share = max(0.0, min(1.0, (moment - since).total_seconds() / length)) if length > 0 else 1.0
        return before + (step.soc_percent - before) * share

    def expected_move(self, moment: datetime) -> float:
        """Return how far the plan expected the charge to get from where it was, up to a moment, in percent points."""
        passed = (step.soc_percent for step in self.plan.steps if step.end <= moment)
        return max((abs(soc - self.soc_percent) for soc in passed), default=0.0)


def _quarter_of(moment: datetime) -> datetime:
    moment = moment.astimezone(UTC)
    return moment.replace(minute=moment.minute // 15 * 15, second=0, microsecond=0)


def known_quarters(price_info: list[dict[str, Any]], now: datetime) -> list[tuple[datetime, float, float | None]]:
    """Return start, price and feed-in price of each quarter hour from the running one up to the first gap."""
    by_start = {dt_util.as_utc(interval["startsAt"]): interval for interval in price_info}
    result = []
    moment = _quarter_of(now)
    while (interval := by_start.get(moment)) is not None and interval.get("total") is not None:
        result.append((interval["startsAt"], float(interval["total"]), interval.get("feed_in")))
        moment += _QUARTER
    return result


def _prices_by_start(
    quarters: list[tuple[datetime, float, float | None]],
) -> dict[datetime, tuple[float, float | None]]:
    return {dt_util.as_utc(start): (price, feed_in) for start, price, feed_in in quarters}


def read_soc(hass: HomeAssistant, entity_id: str) -> float | None:
    """Return the state of charge in percent, or None while the entity tells none."""
    if (state := hass.states.get(entity_id)) is None:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    if not -SOC_TOLERANCE < value < 100 + SOC_TOLERANCE:  # Also refuses what is no number
        return None
    return min(100.0, max(0.0, value))


class ElectricityPricesBatteryCoordinator(DataUpdateCoordinator[ElectricityPricesBatteryPlan]):
    """The plan of one battery."""

    config_entry: ElectricityPricesConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ElectricityPricesConfigEntry,
        subentry: ConfigSubentry,
        home: ElectricityPricesDataUpdateCoordinator,
    ) -> None:
        """Plan the battery of a subentry with the prices of its home."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_battery", update_interval=None)
        self.home = home
        self.subentry_id = subentry.subentry_id
        self.title = subentry.title
        self.settings: dict[str, Any] = dict(subentry.data)
        self.soc_entity = soc_entity_of(subentry.data)
        self._lock = asyncio.Lock()
        self._state: State | None = None
        self._since: datetime | None = None
        self._lost_since: datetime | None = None
        self._cancel_grace: Any = None
        self._cancel: list[Any] = []
        self._cancel_forecast: Any = None
        self._first_since_report: tuple[datetime, ElectricityPricesBatteryPlan] | None = None
        """When the state of charge was last reported, and the first plan made from that report."""

    @callback
    def async_start(self) -> None:
        """Follow the prices, the clock and the state of charge."""
        # Before the listener below, as it forgets at the start which forecasts gave no answer
        async_get_household(self.hass)
        self._cancel = [
            self.home.async_add_listener(self._handle_prices),
            self.home.async_add_time_sensitive_listener(self._handle_quarter_hour),
            async_track_state_change_event(self.hass, [self.soc_entity], self._handle_soc),
            async_track_entity_registry_updated_event(self.hass, self.soc_entity, self._handle_registry),
            # While Home Assistant started, forecasts and the entity may not have been there yet
            async_at_started(self.hass, self._handle_started) if not self.hass.is_running else lambda: None,
        ]

    @callback
    def async_stop(self) -> None:
        """Stop following."""
        for cancel in self._cancel:
            cancel()
        self._cancel = []
        self._cancel_grace_timer()
        if self._cancel_forecast:
            self._cancel_forecast()
            self._cancel_forecast = None
        if self.subentry_id not in self.config_entry.subentries:
            for problem in ("gone", "frozen"):
                ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(problem))

    def _prices(self) -> list[dict[str, Any]]:
        return (self.home.data or {}).get("priceInfo", [])

    def _basis(self) -> int:
        prices = tuple((str(i["startsAt"]), i.get("total"), i.get("feed_in")) for i in self._prices())
        return hash((uses_energy_dashboard(self.hass, self.home.home_config), prices))

    @callback
    def _request(self) -> None:
        self.config_entry.async_create_task(self.hass, self.async_refresh(), f"{DOMAIN}_battery_plan")

    @callback
    def _handle_prices(self) -> None:
        recovered = self.home.last_update_success and not self.last_update_success
        if self.data is None or recovered or self.data.basis != self._basis():
            self._request()

    @callback
    def _handle_started(self, _hass: HomeAssistant) -> None:
        self._request()

    @callback
    def _handle_forecast_due(self, _now: datetime) -> None:
        self._cancel_forecast = None
        self._request()

    @callback
    def _handle_quarter_hour(self, _time_service: Any) -> None:
        self._request()

    @callback
    def _handle_soc(self, _event: Event[EventStateChangedData]) -> None:
        if (soc := read_soc(self.hass, self.soc_entity)) is None:
            if self._lost_since is None:
                self._request()
            return
        if self._lost_since is not None or self.data is None or not self.last_update_success:
            self._request()
            return
        now = dt_util.utcnow()
        expected = self.data.expected_soc(now)
        if (
            expected is not None
            and abs(soc - expected) > SOC_DEVIATION
            and now - self.data.updated_at >= DEVIATION_PAUSE
        ):
            self._request()

    @callback
    def _handle_registry(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """Follow a renamed state of charge; a removed one is reported."""
        if event.data["action"] == "update" and "entity_id" in event.data["changes"]:
            entry = self.config_entry
            if (subentry := entry.subentries.get(self.subentry_id)) is not None:
                data = {**subentry.data, CONF_SOC_ENTITY: event.data["entity_id"]}
                self.hass.config_entries.async_update_subentry(entry, subentry, data=data)
        elif event.data["action"] == "remove":
            self._request()

    def _issue_id(self, problem: str) -> str:
        return f"battery_soc_{problem}_{self.config_entry.entry_id}_{self.subentry_id}"

    @callback
    def _report(self, problem: str, *, exists: bool) -> None:
        """Create or delete the notice of a problem with the state of charge."""
        entry = self.config_entry
        if not exists:
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id(problem))
        # While Home Assistant starts, the entity may just not be there yet
        elif self.hass.state is CoreState.running and self.subentry_id in entry.subentries:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id(problem),
                config_entry_id=entry.entry_id,
                config_subentry_id=self.subentry_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=f"battery_soc_{problem}",
                translation_placeholders={"battery": self.title, "entity": self.soc_entity},
            )

    def _is_soc_frozen(self, now: datetime) -> bool:
        """
        Return whether the state of charge should have moved by now, but was not even reported.

        A battery that rests is expected to: many only report a change.
        """
        state = self.hass.states.get(self.soc_entity)
        if state is None or self._first_since_report is None:
            return False
        reported_at, plan = self._first_since_report
        return (
            state.last_reported == reported_at
            and now - reported_at >= SOC_FROZEN
            and plan.expected_move(now) >= SOC_CLEAR_CHANGE
        )

    @callback
    def _report_missing_entity(self) -> None:
        """Create or delete the notice that the state of charge is gone."""
        gone = (
            self.hass.states.get(self.soc_entity) is None and er.async_get(self.hass).async_get(self.soc_entity) is None
        )
        self._report("gone", exists=gone)

    def _cancel_grace_timer(self) -> None:
        if self._cancel_grace:
            self._cancel_grace()
            self._cancel_grace = None

    async def _async_update_data(self) -> ElectricityPricesBatteryPlan:
        async with self._lock:
            self._report_missing_entity()
            now = dt_util.utcnow()
            soc = read_soc(self.hass, self.soc_entity)
            frozen = soc is not None and self._is_soc_frozen(now)
            self._report("frozen", exists=frozen)
            if soc is None or frozen:
                return self._kept_plan(now)
            self._lost_since = None
            self._cancel_grace_timer()
            state = self.hass.states.get(self.soc_entity)
            data = await self._async_plan(soc, now)
            if state and (self._first_since_report is None or self._first_since_report[0] != state.last_reported):
                self._first_since_report = state.last_reported, data
            return data

    def _kept_plan(self, now: datetime) -> ElectricityPricesBatteryPlan:
        """
        Return the last plan while it stands in for a state of charge that cannot be read.

        It has to have been valid until now, and its prices still have to be those that are known.
        """
        if self._lost_since is None:
            self._lost_since = now
            if self.data is not None:
                self._cancel_grace = async_call_later(self.hass, SOC_GRACE, partial(self._handle_grace_over))
        if (
            self.data is not None
            and self.last_update_success
            and now - self._lost_since < SOC_GRACE
            and self.data.index_at(now) is not None
            and self._prices_hold(self.data, now)
        ):
            return self.data
        msg = f"The state of charge of {self.soc_entity} cannot be read"
        raise UpdateFailed(msg)

    def _prices_hold(self, data: ElectricityPricesBatteryPlan, now: datetime) -> bool:
        """Return whether the prices a plan was made from are still the ones known, from now on."""
        if not self.home.last_update_success:
            return False
        known = _prices_by_start(known_quarters(self._prices(), now))
        begun = _quarter_of(now)
        return all(known.get(start) == price for start, price in data.prices.items() if start >= begun)

    @callback
    def _schedule_forecast(self, now: datetime) -> None:
        """Plan again when the forecast is asked for again, unless the next quarter hour comes first."""
        due = async_get_household(self.hass).forecast_retry_at
        if due is not None and self._cancel_forecast is None and due < _quarter_of(now) + _QUARTER:
            delay = max(timedelta(0), due - dt_util.utcnow()) + timedelta(seconds=1)
            self._cancel_forecast = async_call_later(self.hass, delay, self._handle_forecast_due)

    @callback
    def _handle_grace_over(self, _now: datetime) -> None:
        self._cancel_grace = None
        self._request()

    async def _async_plan(self, soc: float, now: datetime) -> ElectricityPricesBatteryPlan:
        basis = self._basis()
        quarters = known_quarters(self._prices(), now)
        if not self.home.last_update_success or not quarters:
            msg = "No prices from now on"
            raise UpdateFailed(msg)
        currency = get_home_currency(self.config_entry, self.home.home_config)
        battery = battery_of(self.settings, soc, currency)
        begun = _quarter_of(now)
        household = await async_get_household(self.hass).async_get(
            dt_util.as_utc(quarters[-1][0]) + _QUARTER,
            **household_arguments(
                self.settings, uses_dashboard=uses_energy_dashboard(self.hass, self.home.home_config)
            ),
        )
        expected = {
            start: (household.consumption.kwh[index], household.sun.kwh[index])
            for index, start in enumerate(household.starts)
        }
        inputs = [
            Quarter(start, price, feed_in, *expected.get(dt_util.as_utc(start), (0.0, 0.0)))
            for start, price, feed_in in quarters
        ]
        in_state = int((begun - self._since) / _QUARTER) if self._since else 0
        plan = await self.hass.async_add_executor_job(
            partial(
                plan_battery,
                inputs,
                battery,
                running_share=1 - (now - begun) / _QUARTER,
                current_state=self._state,
                quarters_in_state=in_state,
            )
        )
        if plan.steps[0].state is not self._state:
            self._state, self._since = plan.steps[0].state, begun
        if any(problem.kind is ProblemKind.FORECAST_UNAVAILABLE for problem in household.problems):
            self._schedule_forecast(now)
        return ElectricityPricesBatteryPlan(plan, now, soc, household, basis, _prices_by_start(quarters))
