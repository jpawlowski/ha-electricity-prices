"""Several homes in one price zone: each has its own entities and fees, and the zone is fetched once for all of them."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
import re
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.electricity_prices.const import (
    CONF_HOME_ID,
    CONF_HOME_KEY,
    CONF_OPTIONS,
    CONF_PRICE_COMPONENTS,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry
from tests.fees_question import answer_fees
from tests.test_smard import ENERGY_CHARTS, serve_smard

# Several homes with all their entities are set up more than once, which takes a slow runner over ten seconds
pytestmark = [
    pytest.mark.integration,
    pytest.mark.freeze_time("2026-12-29T11:05:00+00:00"),
    pytest.mark.timeout(40),
]

BERLIN = ZoneInfo("Europe/Berlin")
# Early enough for a view of a week ago
FIRST_DAY = datetime(2026, 12, 14, tzinfo=BERLIN)
ZONE = "Germany and Luxembourg"
FIRST_PRICE = "sensor.germany_and_luxembourg_current_electricity_price"
SECOND_PRICE = "sensor.holiday_house_current_electricity_price"


GERMAN_HOME = {"timezone": "Europe/Berlin", "country": "DE"}


def _serve(aioclient_mock: AiohttpClientMocker, days: int = 16) -> None:
    """Answer Energy-Charts with 10 ct for so many days, counted from the first."""
    aioclient_mock.clear_requests()
    serve_smard(aioclient_mock, FIRST_DAY, [100.0] * (days * 96))


async def _add_source(hass: HomeAssistant, zones: list[str]) -> ConfigEntry:
    """Set up Energy-Charts with the zones given."""
    hass.config.country = "DE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"homes": zones})
    result = await answer_fees(flow, await flow.async_configure(result["flow_id"], {"service_1": "smard"}))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    return entry


@pytest.fixture
def exchange_prices(aioclient_mock: AiohttpClientMocker) -> None:
    """Answer Energy-Charts. Before the first setup, which creates the HTTP session the mock replaces."""
    _serve(aioclient_mock)


@pytest.fixture
async def zone_entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> AsyncIterator[ConfigEntry]:
    """An Energy-Charts entry with one home in DE-LU."""
    _serve(aioclient_mock)
    entry = await _add_source(hass, ["DE-LU"])
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)


async def _choose_zone(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Select Add home and DE-LU."""
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    assert result["step_id"] == "zone"
    return await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {CONF_HOME_ID: "DE-LU"}))


async def _add_home(hass: HomeAssistant, entry: ConfigEntry, name: str) -> str:
    """Add a further home in DE-LU and return its subentry ID."""
    before = set(entry.subentries)
    result = await _choose_zone(hass, entry)
    assert result["step_id"] == "name"
    subentries = hass.config_entries.subentries
    result = await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {CONF_NAME: name}))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    [added] = set(entry.subentries) - before
    return added


async def _add_view(hass: HomeAssistant, entry: ConfigEntry, home: str) -> str:
    """Add a view of a week ago for the home with that key and return its subentry ID."""
    before = set(entry.subentries)
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_TIME_TRAVEL), context={"source": SOURCE_USER})
    if result["step_id"] == "home":
        result = await subentries.async_configure(result["flow_id"], {CONF_HOME_ID: home})
    result = await subentries.async_configure(result["flow_id"], {"virtual_time_offset_mode": "days"})
    result = await subentries.async_configure(result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    [added] = set(entry.subentries) - before
    return added


def _set_grid_fee(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, euro: float) -> None:
    subentry = entry.subentries[subentry_id]
    options = {**subentry.data[CONF_OPTIONS], CONF_PRICE_COMPONENTS: [{"kind": "grid_fee", "value": euro}]}
    hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, CONF_OPTIONS: options})


def _key(entry: ConfigEntry, subentry_id: str) -> str:
    data = entry.subentries[subentry_id].data
    return data.get(CONF_HOME_KEY, data[CONF_HOME_ID])


def _unique_ids(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> set[str]:
    return {
        entity.unique_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.config_subentry_id == subentry_id
    }


def _value(hass: HomeAssistant, entity_id: str) -> float:
    state = hass.states.get(entity_id)
    assert state is not None
    return float(state.state)


async def test_a_further_home_is_asked_for_a_name(hass: HomeAssistant, zone_entry: ConfigEntry) -> None:
    result = await _choose_zone(hass, zone_entry)

    assert result["step_id"] == "name"
    assert result["description_placeholders"] == {"zone": ZONE}
    [name] = result["data_schema"].schema
    assert name.default() == f"{ZONE} 2"

    subentries = hass.config_entries.subentries
    result = await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {CONF_NAME: "  "}))
    await hass.async_block_till_done()
    assert result["title"] == f"{ZONE} 2"

    result = await _choose_zone(hass, zone_entry)
    [name] = result["data_schema"].schema
    assert name.default() == f"{ZONE} 3"


async def test_two_homes_have_their_own_fees(hass: HomeAssistant, zone_entry: ConfigEntry) -> None:
    [first] = zone_entry.subentries
    second = await _add_home(hass, zone_entry, "Holiday house")
    view = await _add_view(hass, zone_entry, _key(zone_entry, second))

    assert _key(zone_entry, first) == "DE-LU"
    key = _key(zone_entry, second)
    assert key.startswith("DE-LU_")
    assert zone_entry.subentries[second].unique_id == key
    assert zone_entry.subentries[second].data[CONF_HOME_ID] == "DE-LU"
    assert zone_entry.subentries[view].data[CONF_HOME_KEY] == key
    assert zone_entry.subentries[view].unique_id.startswith(f"{key}_hist_")

    devices = dr.async_get(hass)
    prefix = zone_entry.unique_id
    home_device = devices.async_get_device_by_identifier((DOMAIN, f"{prefix}_{key}"), zone_entry.entry_id)
    view_device = devices.async_get_device_by_identifier((DOMAIN, f"{prefix}_{key}_{view}"), zone_entry.entry_id)
    assert home_device is not None
    assert view_device is not None
    assert view_device.via_device_id == home_device.id
    assert _unique_ids(hass, zone_entry, first).isdisjoint(_unique_ids(hass, zone_entry, second))
    assert all(unique_id.startswith(f"{prefix}_{key}_") for unique_id in _unique_ids(hass, zone_entry, second))

    _set_grid_fee(hass, zone_entry, first, 0.10)
    _set_grid_fee(hass, zone_entry, second, 0.20)
    await hass.async_block_till_done()
    assert _value(hass, FIRST_PRICE) == pytest.approx(20)
    assert _value(hass, SECOND_PRICE) == pytest.approx(30)
    for entity_id in (FIRST_PRICE, SECOND_PRICE):
        assert hass.states.get(entity_id).attributes["energy_price"] == pytest.approx(10)


async def test_homes_and_views_of_a_zone_are_fetched_once(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A second home costs the source no request: neither for today nor for the days before."""
    hass.config.country = "DE"
    _serve(aioclient_mock)
    single = await _add_source(hass, ["DE-LU"])
    requests = aioclient_mock.call_count
    await hass.config_entries.async_remove(single.entry_id)
    _serve(aioclient_mock)

    both = MockConfigEntry(
        domain=DOMAIN,
        unique_id="exchange_public",
        data=dict(single.data),
        subentries_data=[
            home_subentry(subentry_id="01JTESTHOME1", home_id="DE-LU", home=GERMAN_HOME),
            home_subentry(subentry_id="01JTESTHOME2", home_id="DE-LU", key="DE-LU_2", home=GERMAN_HOME),
        ],
    )
    both.add_to_hass(hass)
    assert await hass.config_entries.async_setup(both.entry_id)
    await hass.async_block_till_done()

    assert len(both.runtime_data.homes) == 2
    assert aioclient_mock.call_count == requests
    # Only the home that asked counts a call
    assert sorted(home.coordinator.lifecycle.api_calls_today for home in both.runtime_data.homes.values()) == [0, 1]
    await hass.config_entries.async_unload(both.entry_id)


async def test_removing_the_first_home_leaves_the_second_alone(hass: HomeAssistant, zone_entry: ConfigEntry) -> None:
    [first] = zone_entry.subentries
    second = await _add_home(hass, zone_entry, "Holiday house")
    first_view = await _add_view(hass, zone_entry, "DE-LU")
    second_view = await _add_view(hass, zone_entry, _key(zone_entry, second))
    kept = _unique_ids(hass, zone_entry, second)

    hass.config_entries.async_remove_subentry(zone_entry, first)
    await hass.async_block_till_done()

    # Its view goes with it, and does not pass to the other home in the zone
    assert first_view not in zone_entry.subentries
    assert second_view in zone_entry.subentries
    assert _unique_ids(hass, zone_entry, second) == kept

    third = await _add_home(hass, zone_entry, ZONE)
    assert _key(zone_entry, third) not in ("DE-LU", _key(zone_entry, second))

    for subentry_id in (second, third):
        hass.config_entries.async_remove_subentry(zone_entry, subentry_id)
    await hass.async_block_till_done()
    result = await _choose_zone(hass, zone_entry)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [again] = zone_entry.subentries
    assert _key(zone_entry, again) == "DE-LU"


async def test_two_homes_update_at_the_same_moment(
    hass: HomeAssistant,
    zone_entry: ConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
) -> None:
    """One request for both, also when it fails and when tomorrow's prices have arrived."""
    await _add_home(hass, zone_entry, "Holiday house")
    coordinators = [home.coordinator for home in zone_entry.runtime_data.homes.values()]

    async def update() -> None:
        await asyncio.gather(*(coordinator.async_refresh() for coordinator in coordinators))
        await hass.async_block_till_done()

    # Past 1 p.m. and the longest random wait: tomorrow's prices are looked for, and the source fails
    freezer.move_to("2026-12-29T12:15:00+00:00")

    async def fail_after_a_while(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        # A real request takes time, during which the other home asks too
        # The clock is frozen, so this yields to the event loop instead of sleeping
        for _ in range(100):
            await asyncio.sleep(0)
        return AiohttpClientMockResponse(method, url, status=500)

    aioclient_mock.clear_requests()
    aioclient_mock.get(ENERGY_CHARTS, side_effect=fail_after_a_while)
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/.*"), side_effect=fail_after_a_while)
    await update()
    # Tomorrow is not overdue yet, so Energy-Charts is not asked for it
    assert [url.host for _, url, _, _ in aioclient_mock.mock_calls] == ["www.smard.de"]
    assert all(coordinator.last_update_success for coordinator in coordinators)

    # Published by the next update, an hour later, while Energy-Charts is still left alone
    freezer.move_to("2026-12-29T13:15:00+00:00")
    _serve(aioclient_mock, days=17)
    await update()
    assert aioclient_mock.call_count == 1
    for coordinator in coordinators:
        assert coordinator.data["priceInfo"][-1]["startsAt"].date().day == 30


@pytest.mark.usefixtures("exchange_prices")
async def test_a_home_moves_into_a_zone_in_use_and_back(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The zone has a home already, so the one that comes is a further one, and keeps its entity IDs both ways."""
    tibber = init_integration
    exchange = await _add_source(hass, ["DE-LU"])
    [resident] = exchange.subentries
    resident_ids = _unique_ids(hass, exchange, resident)
    view = await _add_view(hass, tibber, TEST_HOME_ID)
    registry = er.async_get(hass)
    before = {entity.entity_id for entity in er.async_entries_for_config_entry(registry, tibber.entry_id)}
    old_unique_ids = _unique_ids(hass, tibber, TEST_HOME_SUBENTRY_ID)

    async def move(source: ConfigEntry, target: ConfigEntry, home_id: str) -> None:
        subentries = hass.config_entries.subentries
        result = await subentries.async_init(
            (source.entry_id, SUBENTRY_TYPE_HOME),
            context={"source": SOURCE_RECONFIGURE, "subentry_id": TEST_HOME_SUBENTRY_ID},
        )
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": "change_source"})
        result = await subentries.async_configure(result["flow_id"], {"source_home": f"{target.entry_id}/{home_id}"})
        result = await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {}))
        await hass.async_block_till_done()
        assert result["reason"] == "source_changed"

    await move(tibber, exchange, "DE-LU")

    key = _key(exchange, TEST_HOME_SUBENTRY_ID)
    assert key.startswith("DE-LU_")
    assert exchange.subentries[TEST_HOME_SUBENTRY_ID].unique_id == key
    assert exchange.subentries[view].data[CONF_HOME_KEY] == key
    assert _key(exchange, resident) == "DE-LU"
    assert _unique_ids(hass, exchange, resident) == resident_ids
    assert before <= {entity.entity_id for entity in er.async_entries_for_config_entry(registry, exchange.entry_id)}
    assert len(exchange.runtime_data.homes) == 2
    assert len(exchange.runtime_data.views) == 1

    await move(exchange, tibber, TEST_HOME_ID)

    assert list(exchange.subentries) == [resident]
    assert CONF_HOME_KEY not in tibber.subentries[TEST_HOME_SUBENTRY_ID].data
    assert CONF_HOME_KEY not in tibber.subentries[view].data
    assert _unique_ids(hass, tibber, TEST_HOME_SUBENTRY_ID) >= old_unique_ids
    assert _unique_ids(hass, exchange, resident) == resident_ids
    await hass.config_entries.async_unload(exchange.entry_id)


async def test_an_action_that_waits_for_a_request_outlives_a_reload(
    hass: HomeAssistant, zone_entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    release = asyncio.Event()

    aioclient_mock.clear_requests()
    serve_smard(aioclient_mock, FIRST_DAY, [100.0] * (16 * 96), release=release)
    call = hass.async_create_task(
        hass.services.async_call(
            DOMAIN,
            "get_price",
            {"start_time": datetime(2026, 12, 15, tzinfo=BERLIN), "end_time": datetime(2026, 12, 17, tzinfo=BERLIN)},
            blocking=True,
            return_response=True,
        )
    )
    while not aioclient_mock.mock_calls:
        await asyncio.sleep(0)

    await hass.config_entries.async_unload(zone_entry.entry_id)
    release.set()
    result = await call

    assert result is not None
    assert result["interval_count"] == 2 * 96


async def test_a_source_with_an_account_is_asked_directly(init_integration: MockConfigEntry) -> None:
    assert init_integration.runtime_data.price_source is init_integration.runtime_data.provider
