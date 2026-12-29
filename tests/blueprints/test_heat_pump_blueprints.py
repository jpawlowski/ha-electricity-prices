"""The heat pump blueprints in a real Home Assistant."""

import asyncio
from datetime import timedelta
from pathlib import Path
import shutil

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.sensor.definitions import INTERVAL_LEVEL_SENSORS
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

BLUEPRINTS = Path(__file__).parents[2] / "custom_components/electricity_prices/blueprints/automation/electricity_prices"
LEVEL = "sensor.home_current_price_level"
OUTLOOK = "sensor.home_price_outlook_1h"
PERIOD = "binary_sensor.home_best_price_period"
HEAT_PUMP = "climate.heat_pump"
BOOST = 22.0
NORMAL = 20.5


async def _setup(hass: HomeAssistant, tmp_path: Path, blueprint: str, inputs: dict[str, object]) -> list[ServiceCall]:
    """Run the blueprint and return the list its calls to the heat pump are added to."""
    # The blueprints stop unless integration_entities() finds something; for unloaded entities it matches the title.
    entry = MockConfigEntry(domain=DOMAIN, title=DOMAIN)
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, "level", suggested_object_id="home_current_price_level", config_entry=entry
    )

    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints" / "automation" / "electricity_prices"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINTS / f"{blueprint}.yaml", target)

    calls = async_mock_service(hass, "climate", "set_temperature")
    use_blueprint = {
        "path": f"electricity_prices/{blueprint}.yaml",
        "input": {"level_sensor": LEVEL, "heat_pump_entity": HEAT_PUMP, **inputs},
    }
    assert await async_setup_component(hass, "automation", {"automation": {"use_blueprint": use_blueprint}})
    await hass.async_block_till_done()
    return calls


async def _smart_boost(
    hass: HomeAssistant, tmp_path: Path, *, period: str = "off", **inputs: object
) -> list[ServiceCall]:
    hass.states.async_set(PERIOD, period)
    sensors = {"period_sensor": PERIOD, "trend_sensor": OUTLOOK}
    return await _setup(hass, tmp_path, "heat_pump_smart_boost", {**sensors, **inputs})


async def _until_delayed() -> None:
    """Let an automation run up to where it waits, which async_block_till_done() would sit through."""
    for _ in range(50):
        await asyncio.sleep(0)


async def _pass(hass: HomeAssistant, *, seconds: int) -> None:
    await _until_delayed()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await _until_delayed()


async def _quarter(hass: HomeAssistant, level: str, trend_value: int | None) -> None:
    """Start a quarter hour: every sensor writes its own state, the outlook after the level."""
    hass.states.async_set(LEVEL, level)
    await _until_delayed()
    hass.states.async_set(OUTLOOK, "any", {} if trend_value is None else {"trend_value": trend_value})
    await _pass(hass, seconds=7)


async def test_smart_boost_waits_for_the_bottom_and_rides_the_rise(hass: HomeAssistant, tmp_path: Path) -> None:
    """Without a best price period the boost runs from the bottom of a V until prices are no longer cheap."""
    calls = await _smart_boost(hass, tmp_path)

    temperatures = []
    for level, trend_value in (
        ("normal", -2),
        ("cheap", -2),
        ("very_cheap", -1),
        ("very_cheap", 1),
        ("very_cheap", 2),
        ("cheap", 2),
        ("normal", 2),
    ):
        await _quarter(hass, level, trend_value)
        temperatures.append(calls[-1].data["temperature"])

    assert temperatures == [NORMAL, NORMAL, NORMAL, BOOST, BOOST, BOOST, NORMAL]


@pytest.mark.parametrize(
    ("level", "trend_value", "period", "expected"),
    [
        pytest.param("cheap", 0, "off", BOOST, id="cheap and stable"),
        pytest.param("cheap", None, "off", BOOST, id="cheap without an outlook"),
        pytest.param("cheap", -1, "on", BOOST, id="period while prices fall"),
        pytest.param("expensive", 2, "on", BOOST, id="period at any level"),
        pytest.param("expensive", 2, "off", NORMAL, id="rising but not cheap"),
    ],
)
async def test_smart_boost_condition(
    hass: HomeAssistant, tmp_path: Path, level: str, trend_value: int | None, period: str, expected: float
) -> None:
    """A best price period always boosts, outside it the price has to be cheap and must not fall."""
    calls = await _smart_boost(hass, tmp_path, period=period)

    await _quarter(hass, level, trend_value)

    assert calls[-1].data["temperature"] == expected


async def test_smart_boost_decides_once_all_sensors_are_there(hass: HomeAssistant, tmp_path: Path) -> None:
    """A price that got cheap must not start the boost before the outlook says that it goes on falling."""
    calls = await _smart_boost(hass, tmp_path)
    await _quarter(hass, "normal", 0)
    calls.clear()

    await _quarter(hass, "cheap", -1)

    assert [call.data["temperature"] for call in calls] == [NORMAL]


async def _messages(hass: HomeAssistant, tmp_path: Path, shown: list[float | None], steps: list[tuple]) -> list[str]:
    """Run through quarter hours and return the titles sent, with the temperature the heat pump shows at each."""
    messages = async_mock_service(hass, "notify", "phone")
    hass.states.async_set(HEAT_PUMP, "heat", {"temperature": shown[0]})
    await _smart_boost(hass, tmp_path, notify_service="notify.phone")
    await _quarter(hass, "normal", 0)
    messages.clear()
    for temperature, (period, level, trend_value) in zip(shown, steps, strict=True):
        hass.states.async_set(HEAT_PUMP, "heat", {"temperature": temperature})
        hass.states.async_set(PERIOD, period)
        await _quarter(hass, level, trend_value)
    return [message.data["title"].split(" — ")[1] for message in messages]


@pytest.mark.parametrize(
    "shown",
    [
        pytest.param([NORMAL, BOOST, BOOST, NORMAL, BOOST], id="shows what it was set to"),
        pytest.param([None] * 5, id="shows no temperature"),
        pytest.param([18.0] * 5, id="ignores what it was set to"),
        pytest.param([21.0] * 5, id="rounds"),
    ],
)
async def test_smart_boost_tells_when_it_starts_and_ends(
    hass: HomeAssistant, tmp_path: Path, shown: list[float | None]
) -> None:
    """Once for each change, whether the period or the level brought it."""
    steps = [("on", "cheap", 1), ("off", "cheap", 1), ("off", "normal", 1), ("off", "cheap", 1), ("off", "cheap", 2)]

    assert await _messages(hass, tmp_path, shown, steps) == ["Boost Active", "Normal Mode", "Boost Active"]


@pytest.mark.parametrize(
    ("shown", "steps", "expected"),
    [
        pytest.param([NORMAL], [("off", "cheap", -1)], [], id="cheap, but still falling"),
        pytest.param(
            [NORMAL, BOOST], [("on", "cheap", -1), ("off", "cheap", 1)], ["Boost Active"], id="period hands over"
        ),
    ],
)
async def test_smart_boost_keeps_quiet_when_nothing_changes(
    hass: HomeAssistant, tmp_path: Path, shown: list[float | None], steps: list[tuple], expected: list[str]
) -> None:
    """The sensors change one after the other, and the state in between is none."""
    assert await _messages(hass, tmp_path, shown, steps) == expected


async def test_smart_boost_goes_on_while_the_integration_reloads(hass: HomeAssistant, tmp_path: Path) -> None:
    """Sensors that are gone for a moment neither end the boost nor start it again."""
    messages = async_mock_service(hass, "notify", "phone")
    calls = await _smart_boost(hass, tmp_path, notify_service="notify.phone")
    await _quarter(hass, "cheap", 1)
    calls.clear()
    messages.clear()

    for sensor in (PERIOD, LEVEL, OUTLOOK):
        hass.states.async_set(sensor, "unavailable")
    await _pass(hass, seconds=60)
    assert calls == []

    hass.states.async_set(PERIOD, "off")
    await _quarter(hass, "cheap", 1)

    assert calls
    assert {call.data["temperature"] for call in calls} == {BOOST}
    assert messages == []


async def test_smart_boost_ends_when_the_sensors_stay_away(hass: HomeAssistant, tmp_path: Path) -> None:
    """After five minutes, nothing says that the price is still low."""
    calls = await _smart_boost(hass, tmp_path)
    await _quarter(hass, "cheap", 1)
    calls.clear()

    for sensor in (PERIOD, LEVEL, OUTLOOK):
        hass.states.async_set(sensor, "unavailable")
    await _pass(hass, seconds=301)
    await _pass(hass, seconds=7)

    assert [call.data["temperature"] for call in calls] == [NORMAL]


async def test_smart_boost_sets_the_temperature_after_a_reload(hass: HomeAssistant, tmp_path: Path) -> None:
    """The next change of a sensor may be a quarter hour away."""
    hass.states.async_set(LEVEL, "cheap")
    hass.states.async_set(OUTLOOK, "any", {"trend_value": 1})
    calls = await _smart_boost(hass, tmp_path)
    calls.clear()

    hass.bus.async_fire("automation_reloaded")
    await _pass(hass, seconds=7)

    assert [call.data["temperature"] for call in calls] == [BOOST]


async def test_smart_boost_heats_without_the_message(hass: HomeAssistant, tmp_path: Path) -> None:
    """A phone that cannot be reached must not leave the heat pump at the wrong temperature."""
    async_mock_service(hass, "notify", "phone", raise_exception=HomeAssistantError("unreachable"))
    calls = await _smart_boost(hass, tmp_path, notify_service="notify.phone")

    for level, expected in (("normal", NORMAL), ("cheap", BOOST), ("normal", NORMAL)):
        calls.clear()
        await _quarter(hass, level, 1)
        assert calls[-1].data["temperature"] == expected


async def test_price_level_sets_a_temperature_for_every_level(hass: HomeAssistant, tmp_path: Path) -> None:
    """Every state the price level sensor can have leads to its own temperature."""
    calls = await _setup(hass, tmp_path, "heat_pump_price_level", {})
    levels = INTERVAL_LEVEL_SENSORS[0].options
    assert levels is not None

    temperatures = {}
    for level in levels:
        await _quarter(hass, level, 0)
        temperatures[level] = calls[-1].data["temperature"]

    assert temperatures == {
        "very_cheap": 23.0,
        "cheap": 22.0,
        "normal": 20.5,
        "expensive": 19.0,
        "very_expensive": 18.0,
    }
