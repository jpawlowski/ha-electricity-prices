"""The Energy dashboard of Home Assistant as the source of consumption and sun, with a real recorder."""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockModule, mock_integration
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.electricity_prices.coordinator import household as module
from custom_components.electricity_prices.coordinator.dashboard_suggestions import (
    ElectricityPricesBatterySuggestion,
    async_suggest_battery,
    async_suggest_feed_in_price,
)
from custom_components.electricity_prices.coordinator.household import async_get_household, read_dashboard
from custom_components.electricity_prices.logic.household import Household, Origin, Problem, ProblemKind as Kind
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.setup import async_setup_component
from tests.energy_dashboard import BATTERY, GRID, choose_sources, measure, offer_forecast, solar

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 7, 11, 5, tzinfo=BERLIN)
HOUR = timedelta(hours=1)

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-07T10:05:00+00:00")]


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """Prepare the recorder before Home Assistant starts, which the test library asks for."""


@pytest.fixture
async def dashboard(recorder_mock: Recorder, hass: HomeAssistant) -> Callable[..., Any]:
    """Return a function that sets the sources of the Energy dashboard."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    assert await async_setup_component(hass, "energy", {})
    await hass.async_block_till_done()

    async def choose(*sources: dict[str, Any]) -> None:
        await choose_sources(hass, *sources)

    return choose


def _day_of_sun(watt_hours: float = 1000) -> dict[str, dict[str, float]]:
    return {"wh_hours": {NOW.replace(hour=hour, minute=0).isoformat(): watt_hours for hour in range(9, 15)}}


async def _ask(hass: HomeAssistant, **options: Any) -> Household:
    return await async_get_household(hass).async_get(NOW.replace(hour=0, minute=0) + timedelta(days=1), **options)


def _kinds(house: Household) -> list[Kind]:
    return [problem.kind for problem in house.problems]


async def test_a_house_with_sun_and_battery(hass: HomeAssistant, dashboard: Any) -> None:
    """Meters in Wh and kWh add up, and the forecast covers the rest of the day."""
    await dashboard(GRID, solar("roof"), BATTERY)
    await measure(hass, "sensor.grid", lambda local: 0.0 if 9 <= local.hour < 15 else 0.4)
    await measure(hass, "sensor.export", lambda local: 0.5 if 9 <= local.hour < 15 else 0.0)
    await measure(hass, "sensor.sun", lambda local: 1500.0 if 9 <= local.hour < 15 else 0.0, unit="Wh")
    await measure(hass, "sensor.in", lambda local: 0.4 if 9 <= local.hour < 15 else 0.0)
    await measure(hass, "sensor.out", lambda local: 0.2 if local.hour >= 18 else 0.0)
    ask = offer_forecast(hass, _day_of_sun())

    house = await _ask(hass, has_battery=True)

    assert house.problems == ()
    assert house.starts[0] == NOW.replace(minute=0)
    assert len(house.starts) == 13 * 4
    assert house.consumption.origin is Origin.MEASURED
    by_hour = {
        start.astimezone(BERLIN).hour: kwh for start, kwh in zip(house.starts, house.consumption.kwh, strict=True)
    }
    assert [by_hour[hour] * 4 for hour in (12, 16, 20)] == pytest.approx([0.6, 0.4, 0.6])
    assert house.sun.origin is Origin.FORECAST
    assert sum(house.sun.kwh) == pytest.approx(4.0)
    ask.assert_awaited_once_with(hass, "roof")


async def test_homes_share_one_answer_and_ask_rarely(
    hass: HomeAssistant, dashboard: Any, freezer: FrozenDateTimeFactory
) -> None:
    await dashboard(GRID, solar("roof"))
    await measure(hass, "sensor.grid", lambda _: 0.4)
    ask = offer_forecast(hass, _day_of_sun())

    with patch.object(module, "_read_statistics", wraps=module._read_statistics) as read:  # noqa: SLF001 - What costs
        await asyncio.gather(_ask(hass), _ask(hass), _ask(hass))
        assert (read.call_count, ask.await_count) == (1, 1)

        freezer.tick(timedelta(minutes=31))
        await _ask(hass)
        assert (read.call_count, ask.await_count) == (1, 2)

        freezer.tick(timedelta(hours=24))
        await _ask(hass)
        assert read.call_count == 2

        # Other meters say something else at once
        await dashboard(GRID)
        await _ask(hass)
        assert read.call_count == 3


async def test_without_the_dashboard_the_fixed_value_counts(hass: HomeAssistant) -> None:
    """Neither energy nor the recorder is loaded, as in an installation without the default configuration."""
    house = await _ask(hass, fixed_consumption_w=400)

    assert _kinds(house) == [Kind.NO_DASHBOARD]
    assert (house.consumption.origin, set(house.consumption.kwh)) == (Origin.FIXED, {0.1})
    assert house.sun.origin is Origin.NOTHING


async def test_an_empty_dashboard_is_none(hass: HomeAssistant, dashboard: Any) -> None:
    assert _kinds(await _ask(hass)) == [Kind.NO_DASHBOARD]
    await dashboard()
    assert _kinds(await _ask(hass)) == [Kind.NO_DASHBOARD]


async def test_another_home_does_not_get_the_consumption_of_this_house(hass: HomeAssistant, dashboard: Any) -> None:
    await dashboard(GRID, solar("roof"))
    await measure(hass, "sensor.grid", lambda _: 0.4)
    ask = offer_forecast(hass, _day_of_sun())

    house = await _ask(hass, uses_dashboard=False, fixed_consumption_w=200)

    assert (house.consumption.origin, house.sun.origin, house.problems) == (Origin.FIXED, Origin.NOTHING, ())
    ask.assert_not_awaited()


async def test_too_little_history_falls_back_and_is_tried_again(
    hass: HomeAssistant, dashboard: Any, freezer: FrozenDateTimeFactory
) -> None:
    await dashboard({**GRID, "stat_energy_to": None})

    house = await _ask(hass, fixed_consumption_w=400)
    assert house.consumption.origin is Origin.FIXED
    assert house.problems == (Problem(Kind.METER_WITHOUT_DATA, "sensor.grid"), Problem(Kind.TOO_FEW_DAYS))

    await measure(hass, "sensor.grid", lambda _: 0.8)
    freezer.tick(timedelta(hours=1))
    house = await _ask(hass, fixed_consumption_w=400)
    assert house.consumption.origin is Origin.MEASURED
    assert house.consumption.kwh[0] == pytest.approx(0.2)


async def test_a_meter_that_is_new_does_not_count_all_it_ever_counted(hass: HomeAssistant, dashboard: Any) -> None:
    """Its first row in the statistics starts at 5000 kWh."""
    await dashboard({**GRID, "stat_energy_to": None})
    await measure(hass, "sensor.grid", lambda _: 0.4, days=4)

    house = await _ask(hass)

    assert house.consumption.kwh == pytest.approx([0.1] * len(house.starts))
    assert _kinds(house) == [Kind.FEW_DAYS]


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param(None, id="nothing"),
        pytest.param({"wh_hours": {}}, id="empty"),
        pytest.param({}, id="another-form"),
        pytest.param(RuntimeError("no"), id="failure"),
    ],
)
async def test_a_forecast_that_says_nothing_is_named(hass: HomeAssistant, dashboard: Any, answer: Any) -> None:
    await dashboard(GRID, solar("roof", "gone"), solar("garage", meter="sensor.garage"))
    offer_forecast(hass, answer)
    offer_forecast(hass, _day_of_sun(), "garage", "sunnier")

    house = await _ask(hass)

    assert Problem(Kind.FORECAST_UNAVAILABLE, "roof") in house.problems
    assert Problem(Kind.FORECAST_UNAVAILABLE, "gone") in house.problems
    assert sum(house.sun.kwh) == pytest.approx(4.0)


async def test_an_integration_without_forecasts_is_named(hass: HomeAssistant, dashboard: Any) -> None:
    await dashboard(GRID, solar("roof"))
    mock_integration(hass, MockModule("cloudy"), built_in=False)
    MockConfigEntry(domain="cloudy", entry_id="roof").add_to_hass(hass)

    assert Problem(Kind.FORECAST_UNAVAILABLE, "roof") in (await _ask(hass)).problems


async def test_an_earlier_forecast_stands_in_while_it_says_anything(
    hass: HomeAssistant, dashboard: Any, freezer: FrozenDateTimeFactory
) -> None:
    """It covers today, and is named once it is hours old."""
    await dashboard(GRID, solar("roof"))
    ask = offer_forecast(hass, _day_of_sun())
    await _ask(hass)
    ask.return_value = None

    freezer.tick(timedelta(hours=1))
    house = await _ask(hass)
    assert house.sun.origin is Origin.FORECAST
    assert not {Kind.FORECAST_OUTDATED, Kind.FORECAST_UNAVAILABLE} & set(_kinds(house))

    freezer.tick(timedelta(hours=6))
    house = await _ask(hass)
    assert house.sun.origin is Origin.FORECAST
    assert Problem(Kind.FORECAST_OUTDATED, "roof") in house.problems

    freezer.tick(timedelta(hours=6))
    house = await async_get_household(hass).async_get(NOW + timedelta(days=1))
    assert house.sun.origin is Origin.NOTHING
    assert Problem(Kind.FORECAST_UNAVAILABLE, "roof") in house.problems


async def test_a_forecast_that_is_not_ready_is_soon_asked_again(
    hass: HomeAssistant, dashboard: Any, freezer: FrozenDateTimeFactory
) -> None:
    await dashboard(GRID, solar("roof"))
    ask = offer_forecast(hass, None)
    assert (await _ask(hass)).sun.origin is Origin.NOTHING

    # The pauses grow, up to that between two answers
    for minutes in (1, 2, 4, 8, 16, 30, 30):
        freezer.tick(timedelta(minutes=minutes, seconds=-1))
        ask.reset_mock()
        await _ask(hass)
        ask.assert_not_awaited()
        freezer.tick(timedelta(seconds=1))
        await _ask(hass)
        ask.assert_awaited_once()

    ask.return_value = _day_of_sun()
    freezer.tick(timedelta(minutes=30))
    assert (await _ask(hass)).sun.origin is Origin.FORECAST

    # After an answer, the pauses start short again
    ask.return_value = None
    freezer.tick(timedelta(minutes=30))
    await _ask(hass)
    ask.reset_mock()
    freezer.tick(timedelta(minutes=1))
    await _ask(hass)
    ask.assert_awaited_once()


async def test_a_forecast_is_asked_again_once_home_assistant_has_started(hass: HomeAssistant, dashboard: Any) -> None:
    await dashboard(GRID, solar("roof"), solar("garage", meter="sensor.garage"))
    hass.set_state(CoreState.starting)
    late = offer_forecast(hass, None)
    ready = offer_forecast(hass, _day_of_sun(), "garage", "sunnier")
    await _ask(hass)
    late.return_value = _day_of_sun()

    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    house = await _ask(hass)

    assert sum(house.sun.kwh) == pytest.approx(8.0)
    assert (late.await_count, ready.await_count) == (2, 1)


@pytest.mark.parametrize(("was_there_before", "expected"), [(False, 0.4), (True, 1.0)])
async def test_a_pause_is_told_from_a_new_meter(
    hass: HomeAssistant,
    dashboard: Any,
    was_there_before: bool,
    expected: float,
) -> None:
    """The sun has values for the last days only: it is new, or its meter was away for a month."""
    await dashboard({**GRID, "stat_energy_to": None}, solar("roof"))
    await measure(hass, "sensor.grid", lambda _: 0.4)
    if was_there_before:
        await measure(hass, "sensor.sun", lambda _: 0.6, days=60, until=timedelta(days=35))
    await measure(hass, "sensor.sun", lambda _: 0.6, days=5)

    house = await _ask(hass)

    assert house.consumption.kwh[0] * 4 == pytest.approx(expected)


def test_every_form_of_a_source_is_read() -> None:
    """Batteries per direction, a meter of the house, grids that only take or only give, and what nobody knows."""
    found = read_dashboard(
        [
            GRID,
            # From here on partly in the form of Home Assistant 2027.1, where a resource says what flows
            {"resource": "electricity", "type": "meter", "stat_energy_from": None, "stat_energy_to": "sensor.export_2"},
            solar("roof", "roof"),
            {"resource": "electricity", "type": "production", "stat_energy_from": "sensor.balcony"},
            BATTERY,
            {
                "resource": "electricity",
                "type": "storage",
                "stat_energy_from_grid": "sensor.b_grid",
                "stat_energy_from_solar": "sensor.b_sun",
                "stat_energy_to_home": "sensor.b_home",
            },
            {"type": "home", "stat_energy_to": "sensor.house"},
            {"type": "water", "stat_energy_from": "sensor.water"},
            {"resource": "gas", "type": "meter", "stat_energy_from": "sensor.gas"},
            {"type": "something new"},
            "nonsense",
        ]
    )

    meters = found.meters
    assert meters.grid_import == ("sensor.grid",)
    assert meters.grid_export == ("sensor.export", "sensor.export_2")
    assert meters.solar == ("sensor.sun", "sensor.balcony")
    assert meters.battery_charge == ("sensor.in", "sensor.b_grid", "sensor.b_sun")
    assert meters.battery_discharge == ("sensor.out", "sensor.b_home")
    assert meters.house == "sensor.house"
    assert not {"sensor.water", "sensor.gas"} & meters.all
    assert found.forecasts == ("roof",)
    assert found.problems == (Problem(Kind.SUN_WITHOUT_FORECAST, "sensor.balcony"),)


async def test_what_a_form_would_ask_for_again(hass: HomeAssistant, dashboard: Any) -> None:
    """The battery is described as it is measured, without the one false reading, and a fixed payment as it is."""
    powers = [(-1204.0, 0.0)] * 5 + [(0.0, 797.0)] * 5 + [(-9000.0, 9000.0)]
    start = NOW.astimezone(UTC).replace(minute=0) - timedelta(days=2)
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": "sensor.power",
            "unit_class": "power",
            "unit_of_measurement": "W",
        },
        [
            {"start": start + index * HOUR, "min": low, "mean": (low + high) / 2, "max": high}
            for index, (low, high) in enumerate(powers)
        ],
    )
    await async_wait_recording_done(hass)
    hass.states.async_set("sensor.charge", "47", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.size", "3840", {"unit_of_measurement": "Wh", "device_class": "energy_storage"})
    told = {"stat_rate": "sensor.power", "stat_soc": "sensor.charge", "entity_capacity": "sensor.size"}
    await dashboard(GRID | {"number_energy_price_export": 0.0811}, BATTERY | told)

    assert await async_suggest_battery(hass) == ElectricityPricesBatterySuggestion(
        soc_entity="sensor.charge", capacity_kwh=3.84, charge_power_w=1200, discharge_power_w=790
    )
    assert await async_suggest_feed_in_price(hass, hass.config.currency) == 0.0811
    assert await async_suggest_feed_in_price(hass, "XXX") is None

    # Nobody can say which of two batteries is meant
    await dashboard(GRID, BATTERY | told, BATTERY | {"stat_energy_from": "sensor.out2", "stat_energy_to": "sensor.in2"})
    assert await async_suggest_battery(hass) == ElectricityPricesBatterySuggestion()
    assert await async_suggest_feed_in_price(hass, hass.config.currency) is None
