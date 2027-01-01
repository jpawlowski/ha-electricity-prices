"""
What the Energy dashboard already knows and a form would ask for again: the battery and a fixed feed-in payment.

These are suggestions for an empty form. The user sees and confirms them, and nothing follows the dashboard later on.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, PERCENTAGE, UnitOfEnergy
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import EnergyConverter

from .household import HISTORY, async_read_sources

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# A power has to occur in this many hours to count, so that one false reading does not become the limit
PEAK_HOURS = 3
POWER_STEP = 10


@dataclass(frozen=True, slots=True)
class ElectricityPricesBatterySuggestion:
    """What the dashboard tells about the only battery it has."""

    soc_entity: str | None = None
    capacity_kwh: float | None = None
    charge_power_w: int | None = None
    """The highest power measured lately, which the battery may exceed."""
    discharge_power_w: int | None = None


async def async_suggest_battery(hass: HomeAssistant) -> ElectricityPricesBatterySuggestion:
    """Return what the dashboard tells about its battery, nothing if it has none or several."""
    batteries = (await async_read_sources(hass)).get("battery", [])
    if len(batteries) != 1:
        return ElectricityPricesBatterySuggestion()
    [battery] = batteries
    charge, discharge = await _async_peak_powers(hass, battery.get("stat_rate"))
    return ElectricityPricesBatterySuggestion(
        soc_entity=_soc_entity(hass, battery),
        capacity_kwh=_capacity(hass, battery),
        charge_power_w=charge,
        discharge_power_w=discharge,
    )


async def async_suggest_feed_in_price(hass: HomeAssistant, currency: str) -> float | None:
    """Return the fixed amount per kWh that the dashboard counts for feeding in, if it is the same everywhere."""
    if hass.config.currency != currency:
        return None
    amounts = {source.get("number_energy_price_export") for source in (await async_read_sources(hass)).get("grid", [])}
    amounts.discard(None)
    amount = amounts.pop() if len(amounts) == 1 else None
    return float(amount) if isinstance(amount, int | float) and amount > 0 else None


def _soc_entity(hass: HomeAssistant, battery: Mapping[str, Any]) -> str | None:
    entity_id = battery.get("stat_soc")
    state = hass.states.get(entity_id) if entity_id and "." in entity_id else None
    return entity_id if state and state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == PERCENTAGE else None


def _capacity(hass: HomeAssistant, battery: Mapping[str, Any]) -> float | None:
    """Return the usable capacity, which the dashboard has as a number or as an entity."""
    capacity = battery.get("capacity")
    if (entity_id := battery.get("entity_capacity")) and (state := hass.states.get(entity_id)):
        try:
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            capacity = EnergyConverter.convert(float(state.state), unit, UnitOfEnergy.KILO_WATT_HOUR)
        except HomeAssistantError, ValueError:
            return None
    return round(capacity, 2) if isinstance(capacity, int | float) and 0.1 <= capacity <= 1000 else None


async def _async_peak_powers(hass: HomeAssistant, statistic_id: str | None) -> tuple[int | None, int | None]:
    """Return the highest powers into and out of the battery in the last weeks; it counts as positive what comes out."""
    if not statistic_id:
        return None, None
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415 - Only where it is loaded
    from homeassistant.components.recorder.statistics import statistics_during_period  # noqa: PLC0415 - As above

    end = dt_util.utcnow()

    def read(start: datetime, until: datetime) -> list[Any]:
        rows = statistics_during_period(hass, start, until, {statistic_id}, "hour", {"power": "W"}, {"min", "max"})
        return list(rows.get(statistic_id, []))

    rows = await get_instance(hass).async_add_executor_job(read, end - HISTORY, end + timedelta(hours=1))
    return (
        _peak([-row["min"] for row in rows if row.get("min") is not None]),
        _peak([row["max"] for row in rows if row.get("max") is not None]),
    )


def _peak(powers: list[float]) -> int | None:
    """Return the power reached in several hours, in whole steps, or None below what a battery can be set to."""
    reached = sorted(powers, reverse=True)[PEAK_HOURS - 1 : PEAK_HOURS]
    power = int(reached[0] // POWER_STEP) * POWER_STEP if reached else 0
    return power if 50 <= power <= 100000 else None
