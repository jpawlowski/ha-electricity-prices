"""An Energy dashboard for tests: meters with recorded statistics, and an integration that forecasts the sun."""

from collections.abc import Callable
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

from pytest_homeassistant.common import MockConfigEntry, MockModule, mock_integration, mock_platform
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from homeassistant.components.energy import async_get_manager, data as energy_data
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

GRID = {"type": "grid", "stat_energy_from": "sensor.grid", "stat_energy_to": "sensor.export"}
BATTERY = {"type": "battery", "stat_energy_from": "sensor.out", "stat_energy_to": "sensor.in"}


def solar(*forecasts: str, meter: str = "sensor.sun") -> dict[str, Any]:
    """Return a solar source with the config entries of its forecasts."""
    return {"type": "solar", "stat_energy_from": meter, "config_entry_solar_forecast": list(forecasts) or None}


async def choose_sources(hass: HomeAssistant, *sources: dict[str, Any]) -> None:
    """Set the sources of the Energy dashboard, written as before Home Assistant 2027.1, in the running one's form."""
    manager = await async_get_manager(hass)
    # Only a version with the new form can turn a source into it
    migrate = getattr(energy_data, "source_from_legacy", None)
    update = {"sources": [migrate(source) for source in sources]} if migrate else {"energy_sources": list(sources)}
    await manager.async_update(update)  # pyright: ignore[reportArgumentType]


async def measure(
    hass: HomeAssistant,
    meter: str,
    reading: Callable[[datetime], float],
    *,
    unit: str = "kWh",
    days: int = 40,
    until: timedelta = timedelta(0),
) -> None:
    """Record what a meter counted in each hour up to now, as the recorder would have."""
    total = 5000.0
    now = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(days=days)
    rows = []
    while start < now - until:
        total += reading(dt_util.as_local(start))
        rows.append({"start": start, "state": total, "sum": total})
        start += timedelta(hours=1)
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": None,
            "source": "recorder",
            "statistic_id": meter,
            "unit_class": "energy",
            "unit_of_measurement": unit,
        },
        rows,
    )
    await async_wait_recording_done(hass)


def offer_forecast(hass: HomeAssistant, answer: Any, entry_id: str = "roof", domain: str = "sunny") -> AsyncMock:
    """Install an integration with a solar forecast."""
    ask = AsyncMock(**({"side_effect": answer} if isinstance(answer, Exception) else {"return_value": answer}))
    mock_integration(hass, MockModule(domain), built_in=False)
    mock_platform(hass, f"{domain}.energy", SimpleNamespace(async_get_solar_forecast=ask), built_in=False)  # pyright: ignore[reportArgumentType]
    MockConfigEntry(domain=domain, entry_id=entry_id).add_to_hass(hass)
    return ask
