"""The search actions count one's own sun, with an Energy dashboard, a solar forecast and a real recorder."""

from datetime import datetime, timedelta
from itertools import product
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.electricity_prices.const import CONF_ENERGY_DASHBOARD, CONF_FEED_IN, CONF_OPTIONS, DOMAIN
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.components.recorder import Recorder
from homeassistant.config_entries import SOURCE_USER, ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry
from tests.energy_dashboard import BATTERY, GRID, choose_sources, measure, offer_forecast, solar

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 7, 18, 5, tzinfo=BERLIN)
CABIN = "01JTESTHOME2"
ACTIONS = ("find_cheapest_block", "find_cheapest_hours")
FEED_IN = {"enabled": True, "components": [{"kind": "fixed_energy", "value": 0.08, "vat": False}]}

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time(NOW)]


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """Prepare the recorder before Home Assistant starts, which the test library asks for."""


@pytest.fixture
async def sunny_house(recorder_mock: Recorder, hass: HomeAssistant) -> AsyncMock:
    """A house that uses 0.4 kWh in every hour, with 2.4 kWh of sun in each hour from 10 to 14 tomorrow."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    assert await async_setup_component(hass, "energy", {})
    await hass.async_block_till_done()
    await choose_sources(hass, {**GRID, "stat_energy_to": None}, solar("roof"))
    await measure(hass, "sensor.grid", lambda _: 0.4)
    await measure(hass, "sensor.sun", lambda _: 0.0)
    tomorrow = NOW + timedelta(days=1)
    return offer_forecast(
        hass,
        {"wh_hours": {tomorrow.replace(hour=hour, minute=0).isoformat(): 2400 for hour in range(9, 15)}},
    )


def _pay_for_feeding_in(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    subentry = entry.subentries[TEST_HOME_SUBENTRY_ID]
    options = {**subentry.data[CONF_OPTIONS], CONF_FEED_IN: FEED_IN}
    hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, CONF_OPTIONS: options})


async def _find(hass: HomeAssistant, action: str = "find_cheapest_block", **data: Any) -> dict[str, Any]:
    result = await hass.services.async_call(
        DOMAIN,
        action,
        {"duration": "02:00:00", "search_end": (NOW + timedelta(days=1)).isoformat(), **data},
        blocking=True,
        return_response=True,
    )
    await async_wait_recording_done(hass)
    assert result is not None
    return dict(result)


def _start(block: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(block["window"]["start"]).astimezone(BERLIN)


async def test_a_sunny_noon_beats_a_cheap_night(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    """By price it is midnight for 20 ct; at noon the sun covers the run, and feeding in would have paid 8 ct."""
    _pay_for_feeding_in(hass, init_integration)
    await hass.async_block_till_done()

    by_price = await _find(hass, energy_kwh=1.0)
    with_sun = await _find(hass, energy_kwh=1.0, include_own_sun=True)

    assert _start(by_price).hour == 0
    assert "own_sun" not in by_price
    assert 9 <= _start(with_sun).hour < 13
    sun = with_sun["own_sun"]
    assert (sun["counted"], sun["reason"]) == (True, None)
    assert sun["energy_from_sun_kwh"] == pytest.approx(1.0)
    assert sun["energy_from_grid_kwh"] == 0
    assert (sun["cost"], sun["grid_cost"], sun["missed_feed_in"]) == pytest.approx((0.08, 0.0, 0.08))
    assert sun["price_mean"] == pytest.approx(8.0)
    assert (sun["sun_source"], sun["consumption_source"]) == ("forecast", "measured")
    assert datetime.fromisoformat(sun["sun_known_until"]) == datetime(2026, 12, 9, tzinfo=BERLIN)
    # Starting now takes everything from the grid
    now = sun["start_now"]
    assert now["energy_from_sun_kwh"] == 0
    assert now["cost"] == pytest.approx(with_sun["price_comparison"]["start_now"]["cost"])
    assert now["savings"] == pytest.approx(now["cost"] - 0.08)
    # What was there before still says what the grid costs
    window = with_sun["window"]
    assert window["cost"] == pytest.approx(window["price_mean"] / 100, abs=1e-4)
    assert window["price_mean"] > by_price["window"]["price_mean"]


async def test_more_than_the_sun_leaves_over_comes_from_the_grid(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    """2 kWh are left over in an hour of full sun, and nobody pays for them; the run takes 3."""
    found = await _find(hass, power_profile=[3000] * 4, duration="01:00:00", include_own_sun=True)

    sun = found["own_sun"]
    # A little more than on average, as the sun rises and falls within the hours at the edges
    assert 2.0 <= sun["energy_from_sun_kwh"] < 2.3
    assert sun["energy_from_sun_kwh"] + sun["energy_from_grid_kwh"] == pytest.approx(3.0)
    assert sun["missed_feed_in"] == 0
    assert sun["cost"] == sun["grid_cost"]


async def test_the_cheapest_hours_lie_in_the_sun_too(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    _pay_for_feeding_in(hass, init_integration)
    await hass.async_block_till_done()
    data = {"duration": "04:00:00", "min_segment_duration": "00:30:00", "energy_kwh": 4.0}

    by_price = await _find(hass, "find_cheapest_hours", **data)
    with_sun = await _find(hass, "find_cheapest_hours", **data, include_own_sun=True)

    hours = {datetime.fromisoformat(each["starts_at"]).hour for each in with_sun["schedule"]["intervals"]}
    assert hours <= set(range(9, 15))
    assert with_sun["own_sun"]["energy_from_sun_kwh"] == pytest.approx(4.0)
    assert with_sun["own_sun"]["cost"] == pytest.approx(0.32)
    assert with_sun["own_sun"]["start_now"] is None
    # The prices of the answer are those of the grid
    assert with_sun["schedule"]["price_min"] > 20
    assert by_price["schedule"]["cost"] == pytest.approx(by_price["schedule"]["price_mean"] * 4 / 100, abs=1e-3)


async def test_a_distance_from_the_average_counts_what_the_run_costs(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    """No grid price is half of the average, but the sun is free."""
    data = {"energy_kwh": 1.0, "min_distance_from_avg": 50, "allow_relaxation": False}

    assert not (await _find(hass, **data))["window_found"]
    assert (await _find(hass, **data, include_own_sun=True))["window_found"]
    assert not (await _find(hass, "find_cheapest_hours", **data))["intervals_found"]
    assert (await _find(hass, "find_cheapest_hours", **data, include_own_sun=True))["intervals_found"]


async def test_times_after_the_forecast_go_by_their_price(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    """The forecast ends today, so tomorrow is as good as its price, and the answer says what it did not know."""
    sunny_house.return_value = {"wh_hours": {NOW.replace(hour=12, minute=0).isoformat(): 1000}}

    by_price = await _find(hass, energy_kwh=1.0)
    found = await _find(hass, energy_kwh=1.0, include_own_sun=True)

    assert found["window"] == by_price["window"]
    assert found["own_sun"]["counted"]
    assert datetime.fromisoformat(found["own_sun"]["sun_known_until"]) == datetime(2026, 12, 8, tzinfo=BERLIN)
    assert "forecast_ends_early" in found["own_sun"]["problems"]


async def test_a_battery_is_named_as_not_counted(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    await choose_sources(hass, {**GRID, "stat_energy_to": None}, solar("roof"), BATTERY)

    assert "battery_not_counted" in (await _find(hass, energy_kwh=1.0, include_own_sun=True))["own_sun"]["problems"]


async def test_a_battery_of_this_integration_is_named_as_well(
    hass: HomeAssistant, sunny_house: AsyncMock, init_integration: MockConfigEntry
) -> None:
    """The Energy dashboard does not know it, so its charging counts as consumption besides."""
    hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((init_integration.entry_id, "battery"), context={"source": SOURCE_USER})
    await subentries.async_configure(
        result["flow_id"],
        {"soc_entity": "sensor.soc", "capacity_kwh": 2, "charge_power_w": 800, "discharge_power_w": 800},
    )
    await hass.async_block_till_done(wait_background_tasks=True)

    problems = (await _find(hass, energy_kwh=1.0, include_own_sun=True))["own_sun"]["problems"]

    assert {"battery_not_counted", "battery_not_measured"} <= set(problems)


@pytest.mark.parametrize(
    ("missing", "reason"),
    [("dashboard", "no_dashboard"), ("forecast", "no_solar_forecast"), ("statistics", "consumption_unknown")],
)
async def test_what_is_missing_leaves_the_price_and_a_reason(
    hass: HomeAssistant,
    sunny_house: AsyncMock,
    init_integration: MockConfigEntry,
    missing: str,
    reason: str,
) -> None:
    if missing == "dashboard":
        await choose_sources(hass)
    elif missing == "forecast":
        sunny_house.return_value = None
    else:
        await choose_sources(hass, {**GRID, "stat_energy_from": "sensor.new", "stat_energy_to": None}, solar("roof"))

    for action in ACTIONS:
        by_price = await _find(hass, action, energy_kwh=1.0)
        found = await _find(hass, action, energy_kwh=1.0, include_own_sun=True)

        sun = found.pop("own_sun")
        assert found == by_price, action
        assert (sun["counted"], sun["reason"]) == (False, reason), action
        assert sun["cost"] is sun["energy_from_sun_kwh"] is sun["start_now"] is None, action


REFUSED: list[tuple[dict[str, Any], str]] = [
    ({}, "own_sun_without_energy"),
    ({"energy_kwh": 1.0, "price_type": "feed_in"}, "own_sun_with_feed_in"),
    ({"energy_kwh": 1.0, "power_profile": [500] * 8}, "energy_kwh_conflicts_with_power_profile"),
]


async def test_a_call_that_cannot_be_answered_is_refused(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    _pay_for_feeding_in(hass, init_integration)
    await hass.async_block_till_done()

    refused = {}
    for action, (data, key) in product(ACTIONS, REFUSED):
        call = {"duration": "02:00:00", "include_own_sun": True, **data}
        try:
            await hass.services.async_call(DOMAIN, action, call, blocking=True, return_response=True)
        except ServiceValidationError as error:
            refused[action, key] = error.translation_key

    assert refused == {(action, key): key for action, (_, key) in product(ACTIONS, REFUSED)}


@pytest.fixture
async def two_homes(
    hass: HomeAssistant,
    sunny_house: AsyncMock,
    config_entry: MockConfigEntry,
    tibber_viewer: dict[str, Any],
    mock_api: AsyncMock,
) -> Any:
    """Two homes, of which the dashboard can only describe one, and a view of the first."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2"})
    config_entry.add_to_hass(hass)
    for subentry in (
        home_subentry(subentry_id=CABIN, home_id="home-2", title="Cabin"),
        ConfigSubentryData(
            subentry_type=SUBENTRY_TYPE_TIME_TRAVEL,
            unique_id=None,
            title="Yesterday",
            data={"home_id": TEST_HOME_ID, "virtual_time_offset_days": -1},
        ),
    ):
        added = MockConfigEntry(domain=DOMAIN, subentries_data=[subentry])
        [each] = added.subentries.values()
        hass.config_entries.async_add_subentry(config_entry, each)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    yield config_entry
    await hass.config_entries.async_unload(config_entry.entry_id)


async def _reasons(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str | None]:
    """Return what the action says for each device, by the title of its subentry."""
    reasons = {}
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if subentry := entry.subentries.get(device.config_subentry_id or ""):
            found = await _find(hass, energy_kwh=1.0, include_own_sun=True, device_id=device.id)
            reasons[subentry.title] = found["own_sun"]["reason"]
    return reasons


async def _describe(hass: HomeAssistant, entry: MockConfigEntry, subentry_id: str, *, answer: bool) -> None:
    subentry = entry.subentries[subentry_id]
    options = {**subentry.data[CONF_OPTIONS], CONF_ENERGY_DASHBOARD: answer}
    hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()


async def test_only_the_home_of_the_dashboard_has_its_sun(hass: HomeAssistant, two_homes: MockConfigEntry) -> None:
    """Of several homes, none has it until the user says which one the dashboard describes."""
    title = two_homes.subentries[TEST_HOME_SUBENTRY_ID].title
    assert await _reasons(hass, two_homes) == {title: "other_home", "Cabin": "other_home", "Yesterday": "time_travel"}

    await _describe(hass, two_homes, CABIN, answer=True)

    assert await _reasons(hass, two_homes) == {title: "other_home", "Cabin": None, "Yesterday": "time_travel"}
