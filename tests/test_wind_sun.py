"""The forecast of wind and sun, from the setting to the sensor and the action, against files as SMARD serves them."""

import asyncio
from datetime import UTC, datetime, time, timedelta
import re
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.coordinator.forecast_store import DATA_FORECAST_STORE
from custom_components.electricity_prices.coordinator.wind_sun import DATA_WIND_SUN
from custom_components.electricity_prices.logic.wind_sun import find_best_stretch
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations

from .config_flow_handler.test_several_homes_per_zone import _add_source
from .test_constant_price import FIXED, _add_home, _enabled
from .test_octopus_germany import OctopusServer, agreement, malo, place, server
from .test_smard import serve_smard
from .test_smard_setup import _connect

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
NOW = TODAY.replace(hour=11, minute=5)
# Four hours from 1 p.m. tomorrow with more wind and sun than is used
BEST = TODAY + timedelta(days=1, hours=13)
FORECASTS = re.compile(r"https://www\.smard\.de/app/chart_data/(5097|411)/")

__all__ = ["server"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T10:05:00+00:00")]


def _share(moment: datetime) -> float:
    return 120.0 if BEST <= moment < BEST + timedelta(hours=4) else 50.0


def serve_forecasts(
    aioclient_mock: AiohttpClientMocker, *, days: int = 2, release: asyncio.Event | None = None
) -> None:
    """Serve the two forecasts for so many days from today on, the same for every country."""
    monday = TODAY - timedelta(days=TODAY.weekday())
    end = TODAY + timedelta(days=days)

    async def respond(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        if release:
            await release.wait()
        series, name = url.path.split("/")[3], url.path.rpartition("/")[2].removesuffix(".json")
        if name.startswith("index_"):
            return AiohttpClientMockResponse(method, url, json={"timestamps": [int(monday.timestamp() * 1000)]})
        moment = datetime.fromtimestamp(int(name.rpartition("_")[2]) / 1000, UTC)
        values = []
        while moment < monday.astimezone(UTC) + timedelta(days=7):
            value = None if moment >= end else (_share(moment) * 100 if series == "5097" else 10000.0)
            values.append([int(moment.timestamp() * 1000), value])
            moment += timedelta(minutes=15)
        return AiohttpClientMockResponse(method, url, json={"series": values})

    aioclient_mock.get(FORECASTS, side_effect=respond)


def _requests(aioclient_mock: AiohttpClientMocker) -> list[str]:
    return [url.path for _, url, _, _ in aioclient_mock.mock_calls if FORECASTS.match(str(url))]


async def _settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done()
    while tasks := [
        task for task in asyncio.all_tasks() if task.get_name() == "electricity_prices_wind_sun" and not task.done()
    ]:
        await asyncio.wait(tasks)
        await hass.async_block_till_done()


async def _set(hass: HomeAssistant, entry: ConfigEntry, enabled: bool) -> None:
    [home] = entry.subentries
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "wind_sun"})
    result = await subentries.async_configure(result["flow_id"], {"enabled": enabled})
    assert result["type"] is FlowResultType.MENU
    await _settle(hass)


async def _menu(hass: HomeAssistant, entry: ConfigEntry) -> list[str]:
    [home] = entry.subentries
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    return result["menu_options"]  # pyright: ignore[reportTypedDictNotRequiredAccess]


def _sensor(hass: HomeAssistant) -> str | None:
    found = [state.entity_id for state in hass.states.async_all("sensor") if state.entity_id.endswith("_wind_and_sun")]
    assert len(found) <= 1
    return found[0] if found else None


async def _find(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    answer = await hass.services.async_call(
        DOMAIN, "find_wind_and_sun_block", data, blocking=True, return_response=True
    )
    assert answer is not None
    return dict(answer)


@pytest.fixture
async def berlin(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Home Assistant in Germany, and SMARD with both forecasts until the end of tomorrow."""
    hass.config.country = "DE"
    await hass.config.async_set_time_zone("Europe/Berlin")
    serve_forecasts(aioclient_mock)


@pytest.fixture
async def home(hass: HomeAssistant, berlin: None, init_integration: MockConfigEntry) -> MockConfigEntry:
    """A Tibber home in Germany with wind and sun turned on."""
    await _set(hass, init_integration, True)
    return init_integration


@pytest.mark.unit
def test_the_best_stretch() -> None:
    """The quarter hours have to follow each other, and of equal stretches the earliest counts."""
    start = datetime(2026, 12, 29, tzinfo=UTC)
    shares = [(start + timedelta(minutes=15 * index), share) for index, share in enumerate([1, 9, 9, 1, 9, 9, 50])]
    del shares[5]
    assert find_best_stretch(shares, 2) == shares[1:3]
    assert find_best_stretch(shares, 6) is None


async def test_without_the_setting_nobody_is_asked(
    hass: HomeAssistant, berlin: None, init_integration: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """There is no sensor and no request, and the action says where to turn it on."""
    assert "wind_sun" in await _menu(hass, init_integration)
    assert _sensor(hass) is None
    assert _requests(aioclient_mock) == []
    with pytest.raises(ServiceValidationError) as error:
        await _find(hass, duration={"hours": 2})
    assert error.value.translation_key == "no_wind_sun"


async def test_the_sensor(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """The state is the share now; the attributes say what comes and when it is best."""
    sensor = _sensor(hass)
    assert sensor is not None
    state = hass.states.get(sensor)
    assert state is not None
    assert state.state == "50.0"
    assert state.attributes["unit_of_measurement"] == "%"
    assert state.attributes["state_class"] == "measurement"
    assert "SMARD.de" in state.attributes["attribution"]
    forecast = state.attributes["forecast"]
    assert forecast[0] == {"start_time": NOW.replace(minute=0).isoformat(), "share": 50}
    assert forecast[-1]["start_time"] == (TODAY + timedelta(days=2, minutes=-15)).isoformat()
    assert state.attributes["best_start"] == BEST.isoformat()
    assert state.attributes["best_end"] == (BEST + timedelta(hours=3)).isoformat()
    assert state.attributes["best_share"] == 120
    assert state.attributes["fetched_at"] == NOW.isoformat()


async def test_turning_it_off_removes_the_sensor(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """The entity only exists while the setting is on."""
    assert _sensor(hass) is not None
    await _set(hass, home, False)
    assert _sensor(hass) is None


async def test_no_forecast_outside_germany_and_austria(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A home in Germany and Luxembourg is taken to be in Luxembourg where Home Assistant says so."""
    serve_smard(aioclient_mock, TODAY - timedelta(days=6), [100.0] * (8 * 96))
    hass.config.country = "LU"
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = (await _connect(hass))["result"]  # pyright: ignore[reportTypedDictNotRequiredAccess]
    await hass.async_block_till_done()
    assert "wind_sun" not in await _menu(hass, entry)
    hass.config.country = "DE"
    assert "wind_sun" in await _menu(hass, entry)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_homes_of_a_country_share_the_requests(
    hass: HomeAssistant, home: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """A home of another source and entry asks nothing more."""
    asked = _requests(aioclient_mock)
    assert sorted(path.split("/")[3] for path in asked) == ["411", "411", "5097", "5097"]
    serve_smard(aioclient_mock, TODAY - timedelta(days=6), [100.0] * (8 * 96))
    entry = await _add_source(hass, ["DE-LU"])
    await _set(hass, entry, True)
    assert _requests(aioclient_mock) == asked
    assert len([s for s in hass.states.async_all("sensor") if s.entity_id.endswith("_wind_and_sun")]) == 2
    await hass.config_entries.async_unload(entry.entry_id)


async def test_asked_a_few_times_a_day_and_kept_through_failures(
    hass: HomeAssistant,
    home: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The files are read again after four hours; a failure keeps what there is for a day."""
    coordinator = _coordinator(home)
    asked = len(_requests(aioclient_mock))

    async def refresh(**after: float) -> None:
        freezer.move_to(NOW + timedelta(**after))
        async_fire_time_changed(hass)
        await _settle(hass)

    await refresh(hours=3)
    assert len(_requests(aioclient_mock)) == asked
    await refresh(hours=4, minutes=1)
    assert len(_requests(aioclient_mock)) == asked + 2

    aioclient_mock.clear_requests()
    aioclient_mock.get(FORECASTS, status=500)
    await refresh(hours=9)
    assert len(_requests(aioclient_mock)) == 1
    assert coordinator.wind_sun.shares
    await refresh(hours=29)
    assert not coordinator.wind_sun.shares
    assert hass.states.get(_sensor(hass)).state == "unavailable"


async def test_a_restart_keeps_the_forecast(
    hass: HomeAssistant, home: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Nobody is asked before it is due."""
    before = _coordinator(home).wind_sun.shares
    asked = len(_requests(aioclient_mock))
    await hass.config_entries.async_unload(home.entry_id)
    del hass.data[DATA_FORECAST_STORE], hass.data[DATA_WIND_SUN]

    await hass.config_entries.async_setup(home.entry_id)
    await _settle(hass)

    assert before
    assert _coordinator(home).wind_sun.shares == before
    assert len(_requests(aioclient_mock)) == asked


async def test_the_prices_do_not_matter(
    hass: HomeAssistant, home: MockConfigEntry, mock_api: Any, freezer: FrozenDateTimeFactory
) -> None:
    """The sensor stays while the source of the prices fails."""
    [each] = home.runtime_data.homes.values()
    mock_api.side_effect = TimeoutError
    each.coordinator.last_update_success = False
    each.coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get(_sensor(hass)).state == "50.0"


async def test_find_the_best_block(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """The stretch with the most wind and sun, within the times given."""
    answer = await _find(hass, duration={"hours": 4})
    assert answer["window_found"]
    assert answer["window"]["start"] == BEST.isoformat()
    assert answer["window"]["end"] == (BEST + timedelta(hours=4)).isoformat()
    assert answer["window"]["share_mean"] == 120.0
    assert len(answer["window"]["intervals"]) == 16

    deadline = datetime.combine(TODAY, time(20), BERLIN)
    answer = await _find(hass, duration={"hours": 1, "minutes": 1}, must_finish_by=deadline)
    assert answer["duration_minutes"] == 75
    assert answer["window"]["start"] == NOW.replace(minute=0).isoformat()

    answer = await _find(hass, duration={"hours": 2}, must_finish_by=NOW + timedelta(hours=1))
    assert not answer["window_found"]
    assert answer["reason"] == "insufficient_contiguous_window"
    with pytest.raises(ServiceValidationError) as error:
        await _find(hass, duration={"hours": 1}, search_end=NOW - timedelta(hours=2))
    assert error.value.translation_key == "end_before_start"


def _coordinator(entry: MockConfigEntry) -> Any:
    [each] = entry.runtime_data.homes.values()
    return each.coordinator


@pytest.mark.usefixtures("berlin")
async def test_tomorrow_is_asked_for_shortly_after_six(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A fetch before 6 p.m. without tomorrow does not wait four hours."""
    aioclient_mock.clear_requests()
    serve_forecasts(aioclient_mock, days=1)
    freezer.move_to(TODAY.replace(hour=17, minute=45))
    await _set(hass, init_integration, True)
    forecast = _coordinator(init_integration).wind_sun
    assert forecast.fetched_at is not None
    assert not forecast.due
    # Past the longest random wait
    freezer.move_to(TODAY.replace(hour=18, minute=11))
    assert forecast.due


@pytest.mark.parametrize("minutes", ["0", "-30", "721"])
@pytest.mark.usefixtures("home")
async def test_a_duration_from_an_entity_is_checked(hass: HomeAssistant, minutes: str) -> None:
    """What an entity says passes the schema unchecked."""
    hass.states.async_set("input_number.duration", minutes)
    with pytest.raises(ServiceValidationError) as error:
        await _find(hass, duration="input_number.duration")
    assert error.value.translation_key == "value_out_of_range"


async def test_a_home_that_goes_does_not_cancel_the_fetch_of_others(
    hass: HomeAssistant,
    home: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """One who waits is cancelled, as by a reload; the answer still arrives for the others."""
    forecast = _coordinator(home).wind_sun
    release = asyncio.Event()
    aioclient_mock.clear_requests()
    serve_forecasts(aioclient_mock, release=release)
    later = NOW + timedelta(hours=5)
    freezer.move_to(later)
    first = hass.async_create_task(forecast.async_refresh(), eager_start=True)
    second = hass.async_create_task(forecast.async_refresh(), eager_start=True)
    for _ in range(20):
        await asyncio.sleep(0)
    first.cancel()
    release.set()
    await second
    assert forecast.fetched_at == later
    assert len(_requests(aioclient_mock)) == 2


async def test_the_forecast_comes_without_the_prices(
    hass: HomeAssistant,
    home: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A rejected token stops the updates of the prices, not those of the forecast."""
    coordinator = _coordinator(home)
    coordinator._unschedule_refresh()  # noqa: SLF001 - As Home Assistant leaves it after a rejected token.
    coordinator.update_interval = None
    asked = len(_requests(aioclient_mock))
    freezer.move_to(NOW + timedelta(hours=4, minutes=1))
    async_fire_time_changed(hass)
    await _settle(hass)
    assert len(_requests(aioclient_mock)) == asked + 2


async def test_shown_without_any_prices(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """A home whose first price update failed has the forecast all the same."""
    coordinator = _coordinator(home)
    sensor = _sensor(hass)
    coordinator.data = None
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    state = hass.states.get(sensor)
    assert state.state == "50.0"
    assert state.attributes["best_share"] == 120


@pytest.mark.usefixtures("init_integration")
async def test_the_action_offers_no_views(hass: HomeAssistant) -> None:
    """The text of the device field names homes only."""
    field = f"component.{DOMAIN}.services.{{}}.fields.device_id.name"
    for language in ("de", "en", "nb", "nl", "sv"):
        texts = await async_get_translations(hass, language, "services", {DOMAIN})
        assert texts[field.format("find_wind_and_sun_block")] != texts[field.format("find_cheapest_block")], language


async def test_a_home_with_a_constant_price_keeps_the_sensor(
    hass: HomeAssistant, server: OctopusServer, aioclient_mock: AiohttpClientMocker
) -> None:
    """With one price all day, wind and sun are what is left to plan by."""
    hass.config.country = "DE"
    await hass.config.async_set_time_zone("Europe/Berlin")
    serve_forecasts(aioclient_mock)
    server.accounts["A-1"] = [place(malo(agreement(FIXED)))]
    entry = await _add_home(hass)
    # The home is one with a constant price
    assert "average_price_today" not in _enabled(hass, entry)

    await _set(hass, entry, True)
    assert "wind_sun_share" in _enabled(hass, entry)
    sensor = _sensor(hass)
    assert sensor is not None
    registered = er.async_get(hass).async_get(sensor)
    assert registered is not None
    assert registered.disabled_by is None
    await hass.config_entries.async_unload(entry.entry_id)


async def test_a_reset_to_defaults_keeps_the_switch(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """Whether the sensor exists is no preference that could have a default."""
    [subentry] = home.subentries
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (home.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry}
    )
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "reset_to_defaults"})
    await subentries.async_configure(result["flow_id"], {"confirm_reset": True})
    await _settle(hass)
    assert _sensor(hass) is not None


@pytest.mark.usefixtures("home")
async def test_a_time_from_an_entity(hass: HomeAssistant) -> None:
    """A helper with a date and time can say when."""
    later = BEST + timedelta(hours=1)
    for field, moment in (("search_start", BEST), ("search_end", later), ("must_finish_by", later)):
        hass.states.async_set("input_datetime.when", moment.isoformat())
        answer = await _find(hass, duration={"hours": 1}, **{field: "input_datetime.when"})
        assert answer["window_found"], field


async def test_the_block_says_how_far_it_could_look(hass: HomeAssistant, home: MockConfigEntry) -> None:
    """As the price actions do: whether the range is covered, and the latest start for a deadline."""
    deadline = BEST + timedelta(hours=6)
    answer = await _find(hass, duration={"hours": 2}, must_finish_by=deadline)
    assert answer["search_range_covered"]
    assert answer["latest_start"] == (deadline - timedelta(hours=2)).isoformat()

    answer = await _find(hass, duration={"hours": 2}, search_end=TODAY + timedelta(days=3))
    assert not answer["search_range_covered"]
    assert answer["latest_start"] is None
