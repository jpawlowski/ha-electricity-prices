"""A home with a price forecast, from the setting to the actions, with the real flow, coordinator and pool."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
import re
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.coordinator.forecast_store import DATA_FORECAST_STORE
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from . import conftest
from .fees_question import enter_components
from .test_price_forecast_source import forecast_answer
from .test_smard import serve_smard
from .test_smard_setup import FIRST_DAY, _connect

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 29, 12, 5, tzinfo=BERLIN)
PUBLISHED_UNTIL = datetime(2026, 12, 30, tzinfo=BERLIN)
CHEAP_NIGHT = datetime(2027, 1, 1, 2, tzinfo=BERLIN)
SERVER = "https://epexpredictor.batzill.com/prices"
SENSOR = "sensor.germany_and_luxembourg_price_forecast"
SMARD = re.compile("https://www.smard.de/.*")

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T10:05:00+00:00")]


def _forecast() -> dict[str, Any]:
    """Four days from noon on: 20 ct at the exchange, 2 ct for four hours two nights from now."""
    start = NOW.replace(minute=0)
    prices = [200.0] * (4 * 96)
    cheap = int((CHEAP_NIGHT - start) / timedelta(minutes=15))
    prices[cheap : cheap + 16] = [20.0] * 16
    return forecast_answer(start.astimezone(ZoneInfo("UTC")), prices)


def _mock_exchange(aioclient_mock: AiohttpClientMocker) -> None:
    """Answer for the published prices; neither source has any for tomorrow yet."""
    serve_smard(aioclient_mock, FIRST_DAY, _published())


def _published() -> list[float | None]:
    """A week at 10 ct, today the last day of it, with 5 ct from noon to 1 p.m."""
    prices: list[float | None] = [100.0] * (7 * 96)
    prices[6 * 96 + 48 : 6 * 96 + 52] = [50.0] * 4
    return prices


@pytest.fixture
async def entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> AsyncIterator[ConfigEntry]:
    """A home for DE-LU with exchange prices, the forecast off."""
    _mock_exchange(aioclient_mock)
    hass.config.country = "DE"
    await hass.config.async_set_time_zone("Europe/Berlin")
    result = await _connect(hass)
    created = result["result"]  # pyright: ignore[reportTypedDictNotRequiredAccess]
    await hass.async_block_till_done()
    yield created
    await hass.config_entries.async_unload(created.entry_id)


async def _settle(hass: HomeAssistant) -> None:
    """
    Wait until the forecast has arrived.

    Waiting for all background tasks would wait for delayed saves too, which a frozen clock never wakes.
    """
    await hass.async_block_till_done()
    while tasks := [
        task
        for task in asyncio.all_tasks()
        if task.get_name() == "electricity_prices_price_forecast" and not task.done()
    ]:
        await asyncio.wait(tasks)
        await hass.async_block_till_done()


async def _set(hass: HomeAssistant, entry: ConfigEntry, step: str, user_input: dict[str, Any]) -> dict[str, Any]:
    [home] = entry.subentries
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": step})
    result = await subentries.async_configure(result["flow_id"], user_input)
    await _settle(hass)
    return dict(result)


async def _turn_on(hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(SERVER, json=_forecast())
    result = await _set(hass, entry, "price_forecast", {"enabled": True})
    assert result["type"] is FlowResultType.MENU
    await _settle(hass)


def _data(entry: ConfigEntry) -> dict[str, Any]:
    [home] = entry.runtime_data.homes.values()
    return home.coordinator.data


def _states(hass: HomeAssistant) -> dict[str, tuple[str, dict[str, Any]]]:
    return {state.entity_id: (state.state, dict(state.attributes)) for state in hass.states.async_all()}


async def _call(hass: HomeAssistant, action: str, data: dict[str, Any]) -> dict[str, Any]:
    answer = await hass.services.async_call(DOMAIN, action, data, blocking=True, return_response=True)
    assert answer is not None
    return dict(answer)


async def test_without_the_setting_nobody_is_asked(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """There is no sensor, no data and no request."""
    assert hass.states.get(SENSOR) is None
    assert "priceForecast" not in _data(entry)
    assert all("epexpredictor" not in str(call[1]) for call in aioclient_mock.mock_calls)
    with pytest.raises(ServiceValidationError) as error:
        await _call(hass, "get_price", {"start_time": NOW, "end_time": PUBLISHED_UNTIL, "include_forecast": True})
    assert error.value.translation_key == "no_price_forecast"


async def test_nothing_else_changes(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Prices, levels, ratings, periods and every other sensor stay as they were."""
    # Turning the forecast on sets the home up again, so compare with a home that was set up again without it
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    before = _states(hass)
    published = [dict(each) for each in _data(entry)["priceInfo"]]
    periods = _data(entry)["pricePeriods"]

    await _turn_on(hass, entry, aioclient_mock)

    after = _states(hass)
    assert after.pop(SENSOR)
    assert after == before
    assert _data(entry)["priceInfo"] == published
    assert _data(entry)["pricePeriods"] == periods


async def _quarter(hass: HomeAssistant, freezer: FrozenDateTimeFactory, moment: datetime) -> None:
    """Go to a quarter hour, with the timers that refresh the entities then."""
    freezer.move_to(moment)
    async_fire_time_changed(hass, moment)
    await _settle(hass)


async def test_periods_of_predicted_prices_announce_but_never_run(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """The sensors name tomorrow's predicted period and mark it, but without published prices it never turns one on."""
    next_start = "sensor.germany_and_luxembourg_best_price_start"
    running = "binary_sensor.germany_and_luxembourg_best_price_period"
    begin = PUBLISHED_UNTIL + timedelta(hours=2)
    prices = [300.0] * (4 * 96)
    first = int((begin - NOW.replace(minute=0)) / timedelta(minutes=15))
    prices[first : first + 12] = [20.0] * 12
    published = _data(entry)["pricePeriods"]
    aioclient_mock.get(SERVER, json=forecast_answer(NOW.replace(minute=0).astimezone(ZoneInfo("UTC")), prices))
    await _set(hass, entry, "price_forecast", {"enabled": True})
    await _quarter(hass, freezer, NOW.replace(hour=14, minute=0))

    assert _data(entry)["pricePeriods"] == published
    upcoming = hass.states.get(next_start)
    assert upcoming is not None
    assert datetime.fromisoformat(upcoming.state) == begin
    assert upcoming.attributes["forecast"] is True
    state = hass.states.get(running)
    assert state is not None
    assert [each["start"] for each in state.attributes["periods"] if each["forecast"]] == [begin]

    # A setting changed through its entity counts for them too
    [home] = entry.runtime_data.homes.values()
    home.coordinator.set_config_override("best_price_min_period_length", "period_settings", 240)
    home.coordinator.set_config_override("enable_min_periods_best", "relaxation_and_target_periods", value=False)
    await home.coordinator.async_handle_config_override_update()
    assert _data(entry)["forecastPeriods"]["best_price"] == []
    home.coordinator.remove_config_override("best_price_min_period_length", "period_settings")
    home.coordinator.remove_config_override("enable_min_periods_best", "relaxation_and_target_periods")
    await hass.async_block_till_done()
    assert begin in [each["start"] for each in _data(entry)["forecastPeriods"]["best_price"]]

    # Nobody published anything overnight
    await _quarter(hass, freezer, begin + timedelta(minutes=30))
    state = hass.states.get(running)
    assert state is not None
    assert state.state == "off"
    assert not [each for each in state.attributes["periods"] if each["forecast"]]


async def test_the_forecast_starts_where_the_published_prices_end(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Published prices take precedence; each predicted interval says what it is and has no level."""
    await _turn_on(hass, entry, aioclient_mock)

    forecast = _data(entry)["priceForecast"]
    assert forecast[0]["startsAt"] == PUBLISHED_UNTIL
    assert all(each["forecast"] and "level" not in each and "rating_level" not in each for each in forecast)

    state = hass.states.get(SENSOR)
    assert state is not None
    assert datetime.fromisoformat(state.state) == datetime(2027, 1, 2, 12, tzinfo=BERLIN)
    first = state.attributes["forecast"][0]
    assert first == {"start_time": PUBLISHED_UNTIL.isoformat(), "price_per_kwh": 0.2, "forecast": True}
    assert "EpexPredictor" in state.attributes["attribution"]
    assert "SMARD.de" in state.attributes["attribution"]


async def test_components_and_hourly_billing_count_as_for_published_prices(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The same code works both out."""
    await _turn_on(hass, entry, aioclient_mock)

    await enter_components(
        hass,
        entry,
        grid=[{"kind": "grid_fee", "value": 0.1}],
        taxes=[{"kind": "vat", "value": 19}],
        hourly=True,
    )

    first = _data(entry)["priceForecast"][0]
    assert first["total"] == pytest.approx(0.357)
    assert first["energy"] == pytest.approx(0.2)
    assert "level" not in first
    assert "source" not in first


async def test_get_price(hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker) -> None:
    """Predicted prices come on request only, and marked."""
    await _turn_on(hass, entry, aioclient_mock)
    around_midnight = {
        "start_time": PUBLISHED_UNTIL - timedelta(minutes=30),
        "end_time": PUBLISHED_UNTIL + timedelta(minutes=30),
    }

    plain = await _call(hass, "get_price", {**around_midnight, "end_time": PUBLISHED_UNTIL})
    with_forecast = await _call(hass, "get_price", {**around_midnight, "include_forecast": True})

    assert len(plain["price_info"]) == 2
    assert "based_on_forecast" not in plain
    assert all("forecast" not in each for each in plain["price_info"])
    assert [each["forecast"] for each in with_forecast["price_info"]] == [False, False, True, True]
    assert with_forecast["based_on_forecast"]
    assert "EpexPredictor" in with_forecast["attribution"]


@pytest.mark.parametrize("action", ["find_cheapest_block", "find_cheapest_hours"])
async def test_finding_the_cheapest_time(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, action: str
) -> None:
    """The cheap night is only found by who asks for the forecast."""
    await _turn_on(hass, entry, aioclient_mock)
    search = {"duration": {"hours": 1}, "use_base_unit": True}
    ahead = {"search_end_offset_minutes": 4 * 24 * 60, "include_forecast": True}

    plain = await _call(hass, action, search)
    with_forecast = await _call(hass, action, {**search, **ahead})

    result = "window" if action == "find_cheapest_block" else "schedule"
    assert "based_on_forecast" not in plain
    assert plain[result]["price_mean"] == pytest.approx(0.05)
    assert all("forecast" not in each for each in plain[result]["intervals"])
    assert with_forecast["based_on_forecast"]
    assert with_forecast[result]["price_mean"] == pytest.approx(0.02)
    assert all(each["forecast"] for each in with_forecast[result]["intervals"])
    assert datetime.fromisoformat(with_forecast[result]["intervals"][0]["starts_at"]) >= CHEAP_NIGHT


async def test_scheduling_appliances(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The schedule says that it rests on a forecast."""
    await _turn_on(hass, entry, aioclient_mock)
    search = {
        "tasks": [{"name": "dryer", "duration": {"hours": 2}}],
        "search_end_offset_minutes": 4 * 24 * 60,
        "include_forecast": True,
    }

    answer = await _call(hass, "find_cheapest_schedule", search)

    assert answer["based_on_forecast"]
    assert all(each["forecast"] for each in answer["tasks"][0]["intervals"])


async def test_charging_over_several_days(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Two hours of charging go into the cheap night ahead, and the answer says that this is a forecast."""
    await _turn_on(hass, entry, aioclient_mock)
    car = {
        "battery_capacity_kwh": 50,
        "current_soc_kwh": 10,
        "target_soc_kwh": 32,
        "max_charge_power_w": 11000,
        "use_base_unit": True,
    }
    until = {"search_end": datetime(2027, 1, 2, tzinfo=BERLIN), "include_forecast": True}

    plain = await _call(hass, "plan_charging", car)
    ahead = await _call(hass, "plan_charging", {**car, **until})

    assert "based_on_forecast" not in plain
    assert all("forecast" not in each for each in plain["charging"]["schedule"]["intervals"])
    assert ahead["based_on_forecast"]
    assert "EpexPredictor" in ahead["attribution"]
    intervals = ahead["charging"]["schedule"]["intervals"]
    assert all(each["forecast"] for each in intervals)
    assert datetime.fromisoformat(intervals[0]["starts_at"]) >= CHEAP_NIGHT
    # What is predicted is never counted as known
    assert ahead["prices_known_until"] == PUBLISHED_UNTIL.isoformat()
    assert ahead["search_range_covered"] is False


async def test_a_charging_deadline_behind_the_default_end_takes_the_search_with_it(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    await _turn_on(hass, entry, aioclient_mock)
    deadline = datetime(2027, 1, 2, tzinfo=BERLIN)
    car = {
        "current_soc_kwh": 10,
        "target_soc_kwh": 32,
        "max_charge_power_w": 11000,
        "must_reach_soc_kwh": 32,
        "must_reach_by": deadline,
    }

    ahead = await _call(hass, "plan_charging", {**car, "include_forecast": True})
    with pytest.raises(ServiceValidationError) as published_only:
        await _call(hass, "plan_charging", car)

    assert ahead["search_end"] == deadline.isoformat()
    assert ahead["deadline"]["deadline_met"]
    assert ahead["based_on_forecast"]
    assert published_only.value.translation_key == "deadline_outside_search_range"


async def test_charging_with_a_forecast_needs_the_setting_and_no_levels(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    car = {"current_soc_kwh": 1, "target_soc_kwh": 2, "max_charge_power_w": 1000, "include_forecast": True}
    with pytest.raises(ServiceValidationError) as off:
        await _call(hass, "plan_charging", car)
    await _turn_on(hass, entry, aioclient_mock)
    with pytest.raises(ServiceValidationError) as levels:
        await _call(hass, "plan_charging", {**car, "max_price_level": "cheap"})
    full = await _call(hass, "plan_charging", {**car, "current_soc_kwh": 2})

    assert off.value.translation_key == "no_price_forecast"
    assert levels.value.translation_key == "forecast_without_levels"
    assert (full["reason"], full["based_on_forecast"]) == ("already_at_target", False)


async def test_chart_data(hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker) -> None:
    """Every point says whether it is a forecast, in both formats and by the hour."""
    await _turn_on(hass, entry, aioclient_mock)
    params = {"day": ["today"], "include_forecast": True}

    objects = await _call(hass, "get_chartdata", params)
    arrays = await _call(hass, "get_chartdata", {**params, "output_format": "array_of_arrays"})
    hourly = await _call(hass, "get_chartdata", {**params, "resolution": "hourly"})
    plain = await _call(hass, "get_chartdata", {"day": ["today"]})

    assert [each["forecast"] for each in objects["data"][95:97]] == [False, True]
    assert arrays["data"][96] == [PUBLISHED_UNTIL.isoformat(), 0.2, True]
    assert hourly["data"][24] == {"start_time": PUBLISHED_UNTIL.isoformat(), "price_per_kwh": 0.2, "forecast": True}
    assert objects["based_on_forecast"]
    assert len(plain["data"]) == 96
    assert "based_on_forecast" not in plain


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("find_cheapest_block", {"duration": {"hours": 1}, "max_price_level": "cheap"}),
        ("get_chartdata", {"level_filter": ["cheap"]}),
    ],
)
async def test_no_levels_for_predicted_prices(
    hass: HomeAssistant,
    entry: ConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    action: str,
    data: dict[str, Any],
) -> None:
    """A level filter and the forecast exclude each other."""
    await _turn_on(hass, entry, aioclient_mock)

    with pytest.raises(ServiceValidationError) as error:
        await _call(hass, action, {**data, "include_forecast": True})

    assert error.value.translation_key == "forecast_without_levels"


async def test_a_server_that_fails(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """The published prices do not care, and the last forecast stays."""
    await _turn_on(hass, entry, aioclient_mock)
    [home] = entry.runtime_data.homes.values()
    aioclient_mock.clear_requests()
    _mock_exchange(aioclient_mock)
    aioclient_mock.get(SERVER, status=500)

    for hours in (4, 9):
        freezer.tick(timedelta(hours=hours))
        await home.coordinator.async_refresh()
        await _settle(hass)
        assert home.coordinator.last_update_success
        assert home.coordinator.data["priceForecast"]


async def test_the_server_is_asked_rarely(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Not at every update, but again after three hours."""
    await _turn_on(hass, entry, aioclient_mock)
    [home] = entry.runtime_data.homes.values()

    def asked() -> int:
        return sum("epexpredictor" in str(call[1]) for call in aioclient_mock.mock_calls)

    first = asked()
    assert first == 1
    for minutes, expected in ((15, first), (180, first + 1)):
        freezer.tick(timedelta(minutes=minutes))
        await home.coordinator.async_refresh()
        await _settle(hass)
        assert asked() == expected


async def test_an_own_server(hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker) -> None:
    """A mistake keeps the form open; an address is stored in one form."""
    result = await _set(hass, entry, "price_forecast", {"enabled": True, "forecast_server": "http://a:b@host"})
    assert result["errors"] == {"forecast_server": "invalid_server_url"}

    aioclient_mock.get("http://forecast.local:8000/prices", json=_forecast())
    await _set(hass, entry, "price_forecast", {"enabled": True, "forecast_server": "HTTP://forecast.local:8000/"})

    [home] = entry.subentries.values()
    assert home.data["options"]["price_forecast"] == {
        "enabled": True,
        "forecast_server": "http://forecast.local:8000",
    }
    assert _data(entry)["priceForecast"]


async def test_turning_it_off_removes_the_sensor(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Nothing of it stays."""
    await _turn_on(hass, entry, aioclient_mock)

    await _set(hass, entry, "price_forecast", {"enabled": False})

    assert hass.states.get(SENSOR) is None
    assert er.async_get(hass).async_get(SENSOR) is None
    assert "priceForecast" not in _data(entry)


async def test_a_finished_price_is_derived_from_the_known_days(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: AsyncMock,
    aioclient_mock: AiohttpClientMocker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tibber in Germany: VAT on the exchange price plus what it does not itemise."""

    def intervals(first_day: datetime, days: int) -> list[dict[str, Any]]:
        result = []
        for index in range(days * 96):
            starts_at = first_day + timedelta(minutes=15 * index)
            energy = round(0.05 + 0.01 * (starts_at.day % 5) + 0.0005 * (index % 96), 4)
            total = round(1.19 * energy + 0.15, 4)
            result.append(
                {"startsAt": starts_at.isoformat(), "total": total, "energy": energy, "tax": total - energy}
                | {"level": "NORMAL"}
            )
        return result

    monkeypatch.setattr(conftest, "_intervals", intervals)
    aioclient_mock.get(SERVER, json=_forecast())
    config_entry.add_to_hass(hass)
    [subentry] = config_entry.subentries.values()
    options = {**subentry.data["options"], "price_forecast": {"enabled": True}}
    hass.config_entries.async_update_subentry(config_entry, subentry, data={**subentry.data, "options": options})
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _settle(hass)

    forecast = _data(config_entry)["priceForecast"]
    assert forecast[0]["energy"] == pytest.approx(0.2)
    assert forecast[0]["total"] == pytest.approx(1.19 * 0.2 + 0.15, abs=0.001)

    await hass.config_entries.async_unload(config_entry.entry_id)


@pytest.mark.parametrize(
    "action", ["find_cheapest_block", "find_cheapest_hours", "find_cheapest_schedule", "plan_charging"]
)
async def test_a_published_result_is_compared_with_published_prices(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, action: str
) -> None:
    """Nothing in an answer that rests on no forecast may come from one, though dearer predicted prices are in range."""
    await _turn_on(hass, entry, aioclient_mock)
    wanted = (
        {"tasks": [{"name": "dryer", "duration": {"hours": 1}}]}
        if action == "find_cheapest_schedule"
        else {"duration": {"hours": 1}}
    )
    if action == "plan_charging":
        wanted = {"current_soc_kwh": 1, "target_soc_kwh": 2, "max_charge_power_w": 4000}
    search = {**wanted, "use_base_unit": True, "include_comparison_details": True}

    plain = await _call(hass, action, search)
    with_forecast = await _call(hass, action, {**search, "include_forecast": True})

    def comparison(answer: dict[str, Any]) -> Any:
        return answer["tasks"][0]["price_comparison"] if "tasks" in answer else answer["price_comparison"]

    assert not with_forecast["based_on_forecast"]
    assert comparison(with_forecast)["comparison_price_max"] == pytest.approx(0.1)
    assert comparison(with_forecast) == comparison(plain)


async def test_a_restart_keeps_the_forecast(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Nobody is asked until it is due, and one the server cannot renew stays in use."""
    await _turn_on(hass, entry, aioclient_mock)
    before = _data(entry)["priceForecast"]
    assert before

    async def restart(**after: float) -> int:
        """Start anew with nothing but the files, and return how often the server was asked."""
        await hass.config_entries.async_unload(entry.entry_id)
        del hass.data[DATA_FORECAST_STORE]
        freezer.tick(timedelta(**after))
        aioclient_mock.clear_requests()
        _mock_exchange(aioclient_mock)
        aioclient_mock.get(SERVER, status=500)
        await hass.config_entries.async_setup(entry.entry_id)
        await _settle(hass)
        return sum("epexpredictor" in str(call[1]) for call in aioclient_mock.mock_calls)

    assert await restart(minutes=10) == 0
    assert _data(entry)["priceForecast"] == before
    assert await restart(hours=3) == 1
    assert _data(entry)["priceForecast"] == before
    assert await restart(hours=22) == 1
    assert not _data(entry)["priceForecast"]


async def test_a_forecast_ages_while_the_prices_fail(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """It is asked for all the same, and an old one is not shown though nothing rebuilds the data."""
    await _turn_on(hass, entry, aioclient_mock)
    [home] = entry.runtime_data.homes.values()
    coordinator = home.coordinator
    aioclient_mock.clear_requests()
    aioclient_mock.get(SMARD, status=500)
    aioclient_mock.get(SERVER, json=_forecast())

    async def update(hours: int) -> int:
        freezer.tick(timedelta(hours=hours))
        # The first update of a new day only turns the data over, the second one fetches
        for _ in range(2):
            await coordinator.async_refresh()
            await _settle(hass)
        return sum("epexpredictor" in str(call[1]) for call in aioclient_mock.mock_calls)

    # Two days on, the pool has nothing for today, so the update of the prices fails
    assert await update(48) >= 1
    assert not coordinator.last_update_success
    assert coordinator.price_forecast

    aioclient_mock.clear_requests()
    aioclient_mock.get(SMARD, status=500)
    aioclient_mock.get(SERVER, status=500)
    assert await update(25) == 1
    assert not coordinator.price_forecast


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"content": b"\xff\xfe"}, id="not text"),
        pytest.param({"text": '{"prices":[{"startsAt":"2026-12-29T10:00:00Z","total":' + "9" * 400 + "}]}"}, id="huge"),
        pytest.param({"status": 429, "headers": {"Retry-After": "999999999999999"}}, id="endless wait"),
        pytest.param({"exc": RuntimeError("unforeseen")}, id="anything else"),
    ],
)
async def test_every_failure_is_followed_by_a_rest(
    hass: HomeAssistant,
    entry: ConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    answer: dict[str, Any],
) -> None:
    """Not another request at the next update."""
    aioclient_mock.get(SERVER, **answer)
    await _set(hass, entry, "price_forecast", {"enabled": True})
    [home] = entry.runtime_data.homes.values()

    for _ in range(3):
        freezer.tick(timedelta(minutes=15))
        await home.coordinator.async_refresh()
        await _settle(hass)

    assert sum("epexpredictor" in str(call[1]) for call in aioclient_mock.mock_calls) == 1


async def test_chart_data_ends_with_the_days_asked_for(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Once tomorrow is published, the forecast does not follow today."""
    await _turn_on(hass, entry, aioclient_mock)

    today = await _call(hass, "get_chartdata", {"day": ["yesterday"], "include_forecast": True})
    meta = await _call(hass, "get_chartdata", {"day": ["today"], "include_forecast": True, "metadata": "only"})
    plain = await _call(hass, "get_chartdata", {"day": ["today"], "metadata": "only"})

    assert len(today["data"]) == 96
    assert not today["based_on_forecast"]
    assert meta["based_on_forecast"]
    assert "EpexPredictor" in meta["attribution"]
    assert meta["metadata"]["price_stats"]["combined"]["max"] == pytest.approx(0.2)
    assert meta["metadata"]["time_range"]["end"] > plain["metadata"]["time_range"]["end"]
    assert meta["metadata"]["yaxis_suggested"]["max"] > plain["metadata"]["yaxis_suggested"]["max"]
    assert "based_on_forecast" not in plain


async def test_the_default_server_is_not_stored(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """So a home follows the default should it move."""
    aioclient_mock.get(SERVER, json=_forecast())

    await _set(
        hass, entry, "price_forecast", {"enabled": True, "forecast_server": "https://epexpredictor.batzill.com/"}
    )

    [home] = entry.subentries.values()
    assert home.data["options"]["price_forecast"] == {"enabled": True}


async def test_chart_data_of_a_day_that_is_only_predicted(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """The forecast begins with that day, so nothing is left out before it."""
    await _turn_on(hass, entry, aioclient_mock)

    tomorrow = await _call(hass, "get_chartdata", {"day": ["tomorrow"], "include_forecast": True})

    assert tomorrow["based_on_forecast"]
    assert all(point["forecast"] for point in tomorrow["data"])


@pytest.mark.parametrize("action", ["find_cheapest_block", "find_cheapest_hours"])
async def test_the_distance_from_the_average_is_that_of_published_prices(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker, action: str
) -> None:
    """Dearer predicted prices must not make a usual price look cheap."""
    await _turn_on(hass, entry, aioclient_mock)
    after_the_cheap_hour = datetime(2026, 12, 29, 14, tzinfo=BERLIN)
    search = {
        "duration": {"hours": 1},
        "min_distance_from_avg": 20,
        "allow_relaxation": False,
        "search_start": after_the_cheap_hour,
    }

    plain = await _call(hass, action, search)
    with_forecast = await _call(hass, action, {**search, "include_forecast": True})

    assert not with_forecast["based_on_forecast"]
    assert with_forecast["reason"] == plain["reason"]
    assert "distance_threshold" in plain["reason"]
