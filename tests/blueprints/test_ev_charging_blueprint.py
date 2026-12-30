"""The EV charging blueprint asked before the prices reach the deadline."""

from collections.abc import AsyncGenerator
from datetime import datetime, timedelta
from pathlib import Path
import shutil
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import CoreState, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .test_appliance_blueprints import BLUEPRINTS, tick_through

BERLIN = ZoneInfo("Europe/Berlin")
# Asked in the morning for seven o'clock the next day; what is known ends at midnight
PLAN = datetime(2026, 12, 15, 10, 0, tzinfo=BERLIN)
MIDNIGHT = datetime(2026, 12, 16, tzinfo=BERLIN)
CHEAP_NIGHT = datetime(2026, 12, 16, 2, 0, tzinfo=BERLIN)
DEADLINE = datetime(2026, 12, 16, 7, 0, tzinfo=BERLIN)
LATEST = DEADLINE - timedelta(hours=2)
CHARGER = "switch.charger"
WAITING = "input_boolean.ev_waiting"


@pytest.fixture(autouse=True)
async def stop_automation(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Stop the script that waits when a test ends."""
    yield
    if hass.services.has_service("automation", "turn_off"):
        await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


class Charger:
    """A charger, and a price source that has published up to a moment."""

    def __init__(self) -> None:
        """Nothing has happened yet."""
        self.until = MIDNIGHT
        self.on: list[datetime] = []
        self.calls: list[dict[str, Any]] = []


async def _setup(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory) -> Charger:
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(PLAN - timedelta(minutes=1))
    charger = Charger()
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINTS / "ev_charging.yaml", target)
    entry = MockConfigEntry(domain="electricity_prices", title="electricity_prices")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "electricity_prices", "price", config_entry=entry)

    async def find(call: ServiceCall) -> dict[str, Any]:
        charger.calls.append(dict(call.data))
        now = dt_util.now()
        end = dt_util.parse_datetime(call.data["must_finish_by"])
        assert end is not None
        covered = charger.until >= end
        start = (
            CHEAP_NIGHT if covered and now < CHEAP_NIGHT else min(now + timedelta(hours=1), end - timedelta(hours=2))
        )
        start = max(start, now)
        segment = {"start": start.isoformat(), "end": (start + timedelta(hours=2)).isoformat(), "price_mean": 10}
        return {
            "success": True,
            "intervals_found": True,
            "price_unit": "ct/kWh",
            "search_range_covered": covered,
            "latest_start": (end - timedelta(hours=2)).isoformat(),
            "schedule": {"segment_count": 1, "segments": [segment]},
        }

    async def turn_on(call: ServiceCall) -> None:
        charger.on.append(dt_util.now())
        hass.states.async_set(CHARGER, "on")

    async def turn_off(call: ServiceCall) -> None:
        hass.states.async_set(CHARGER, "off")

    hass.services.async_register(
        "electricity_prices", "find_cheapest_hours", find, supports_response=SupportsResponse.OPTIONAL
    )
    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    hass.states.async_set(CHARGER, "off")
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"ev_waiting": {}}})
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "EV",
                "use_blueprint": {
                    "path": "electricity_prices/ev_charging.yaml",
                    "input": {
                        "charger_switch": CHARGER,
                        "plan_time": "10:00:00",
                        "charge_duration": "02:00:00",
                        "search_start": "10:00:00",
                        "waiting_helper": WAITING,
                    },
                },
            }
        },
    )
    await hass.async_block_till_done()
    await tick_through(hass, freezer, 90, fire_all=False)
    assert len(charger.calls) == 1
    return charger


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime) -> None:
    await tick_through(hass, freezer, int((moment - dt_util.now()).total_seconds()), step=60, fire_all=False)


async def _publish(hass: HomeAssistant, freezer: FrozenDateTimeFactory, charger: Charger) -> None:
    charger.until = MIDNIGHT + timedelta(days=1)
    hass.bus.async_fire("electricity_prices_data_updated", {})
    await tick_through(hass, freezer, 30, fire_all=False)


@pytest.mark.parametrize("publish", [True, False], ids=["prices_arrive", "prices_never_arrive"])
async def test_charging_waits_for_the_night(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory, publish: bool
) -> None:
    """Nothing is charged in the morning; with the prices in the cheap night, without them just in time."""
    charger = await _setup(hass, tmp_path, freezer)
    await _to(hass, freezer, PLAN + timedelta(hours=3))
    assert not charger.on
    assert hass.states.get(WAITING).state == "on"

    if publish:
        await _publish(hass, freezer, charger)
        assert hass.states.get(WAITING).state == "off"
        start = CHEAP_NIGHT
    else:
        start = LATEST
    await _to(hass, freezer, start + timedelta(minutes=5))

    assert len(charger.on) == 1
    assert start <= charger.on[0] < start + timedelta(minutes=5)


async def test_charging_after_a_restart(hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory) -> None:
    """A plan that waited is taken up again; one that had charged is not."""
    charger = await _setup(hass, tmp_path, freezer)
    for service in ("turn_off", "turn_on"):
        if service == "turn_on":
            hass.set_state(CoreState.not_running)
        await hass.services.async_call("automation", service, {"entity_id": "all"}, blocking=True)
    await hass.async_start()
    await tick_through(hass, freezer, 30, fire_all=False)
    assert len(charger.calls) == 2

    await _publish(hass, freezer, charger)
    await _to(hass, freezer, CHEAP_NIGHT + timedelta(hours=3))
    assert len(charger.on) == 1


async def test_a_charger_switched_on_by_hand_is_not_charged_again(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Somebody charges while the plan waits: the plan is dropped."""
    charger = await _setup(hass, tmp_path, freezer)
    hass.states.async_set(CHARGER, "on")
    await tick_through(hass, freezer, 30, fire_all=False)
    hass.states.async_set(CHARGER, "off")
    await _publish(hass, freezer, charger)
    await _to(hass, freezer, DEADLINE)

    assert not charger.on
