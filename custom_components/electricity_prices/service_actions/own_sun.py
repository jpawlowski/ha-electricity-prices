"""
The option of the search actions to count one's own sun.

It never fails a call because something is missing in the house: without a forecast of the sun the search goes by price
alone, and the answer says why, so that an automation works either way.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator.household import async_get_household
from custom_components.electricity_prices.logic.household import Origin, ProblemKind
from custom_components.electricity_prices.logic.own_sun import RunWithSun, surplus_of
from custom_components.electricity_prices.utils.battery_config import iter_batteries
from custom_components.electricity_prices.utils.home_config import home_config_of_view, uses_energy_dashboard
from homeassistant.exceptions import ServiceValidationError

from .helpers import PRICE_TYPE_CONSUMPTION

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from custom_components.electricity_prices.logic.household import Household

BATTERY_NOT_COUNTED = "battery_not_counted"


@dataclass(frozen=True, slots=True)
class OwnSun:
    """What is known of the sun of a home for a run."""

    run: RunWithSun | None
    """The run with the sun, None if the search has to go by price alone."""
    reason: str | None = None
    """Why it has to."""
    household: Household | None = None

    def fields(
        self,
        intervals: list[dict[str, Any]] | None,
        *,
        time_zone: Any,
        unit_factor: int = 1,
        start_now: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        Return what the answer says about one's own sun. All fields are always there.

        Args:
            intervals: The price intervals of the result, None if nothing was found.
            time_zone: The time zone of the home.
            unit_factor: What turns a price into the unit of the answer.
            start_now: The price intervals of a run that starts right away, if there are prices for one.

        """
        house = self.household
        answer: dict[str, Any] = {
            "counted": self.run is not None,
            "reason": self.reason,
            "energy_from_sun_kwh": None,
            "energy_from_grid_kwh": None,
            "cost": None,
            "grid_cost": None,
            "missed_feed_in": None,
            "price_mean": None,
            "start_now": None,
            "sun_known_until": house.sun_known_until.astimezone(time_zone).isoformat()
            if house and house.sun_known_until
            else None,
            "sun_source": house.sun.origin.value if house else None,
            "consumption_source": house.consumption.origin.value if house else None,
            "problems": self._problems(),
        }
        if self.run is None or not intervals:
            return {"own_sun": answer}
        found = self.run.cost(intervals)
        answer |= {
            "energy_from_sun_kwh": round(found.from_sun_kwh, 4),
            "energy_from_grid_kwh": round(found.from_grid_kwh, 4),
            "cost": round(found.cost, 4),
            "grid_cost": round(found.grid_cost, 4),
            "missed_feed_in": round(found.missed_feed_in, 4),
            "price_mean": round(found.cost / (found.from_sun_kwh + found.from_grid_kwh) * unit_factor, 4),
        }
        if start_now:
            now = self.run.cost(start_now)
            answer["start_now"] = {
                "energy_from_sun_kwh": round(now.from_sun_kwh, 4),
                "cost": round(now.cost, 4),
                "savings": round(now.cost - found.cost, 4),
            }
        return {"own_sun": answer}

    def _problems(self) -> list[str]:
        """Return what makes the numbers less certain, as codes."""
        if self.household is None:
            return []
        problems = [problem.kind.value for problem in self.household.problems]
        # The reason says these already
        problems = [code for code in problems if code != self.reason]
        if self.run is not None and self.household.has_battery:
            problems.append(BATTERY_NOT_COUNTED)
        return list(dict.fromkeys(problems))


def validate_own_sun(price_type: str, energy_kwh: float | None, power_profile: list[int] | None) -> None:
    """
    Check that a call that wants its own sun counted says what the run uses.

    Raises:
        ServiceValidationError: If it does not, or asks for the best time to feed in.

    """
    if price_type != PRICE_TYPE_CONSUMPTION:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="own_sun_with_feed_in")
    if energy_kwh is None and not power_profile:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="own_sun_without_energy")


async def async_own_sun(
    coordinator: ElectricityPricesDataUpdateCoordinator,
    *,
    until: datetime,
    now: datetime,
    duration: timedelta,
    energy_kwh: float | None,
    power_profile: list[int] | None,
) -> OwnSun:
    """
    Return the sun a run can count on, or why it cannot.

    Args:
        coordinator: The coordinator of the target.
        until: The end of the search range.
        now: The current moment; a run may be compared with one that starts now.
        duration: How long the run takes.
        energy_kwh: The energy of the run.
        power_profile: Its power in each quarter hour instead.

    """
    if coordinator.view is not None:
        return OwnSun(None, "time_travel")
    if not uses_energy_dashboard(coordinator.hass, coordinator.home_config):
        return OwnSun(None, "other_home")
    entry, home = coordinator.config_entry, coordinator.home_config
    has_battery = any(
        (owner := home_config_of_view(entry, battery)) and owner.subentry_id == home.subentry_id
        for battery in iter_batteries(entry)
    )
    household = await async_get_household(coordinator.hass).async_get(
        max(until, now + duration), has_battery=has_battery
    )
    if any(problem.kind is ProblemKind.NO_DASHBOARD for problem in household.problems):
        return OwnSun(None, ProblemKind.NO_DASHBOARD.value, household)
    if household.sun.origin is Origin.NOTHING:
        return OwnSun(None, "no_solar_forecast", household)
    if household.consumption.origin is Origin.NOTHING:
        return OwnSun(None, "consumption_unknown", household)
    return OwnSun(RunWithSun(surplus_of(household), energy_kwh, power_profile), None, household)
