"""Moving a home to another price source, through the real flows, with both sources set up."""

from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from functools import partial
import re
from types import MappingProxyType
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

import custom_components.electricity_prices as integration
from custom_components.electricity_prices.api import (
    CONF_SERVICES,
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.api.exchange.provider import (
    ElectricityPricesExchangeProvider as ExchangeProvider,
)
from custom_components.electricity_prices.api.price_basis import ALL_PARTS
from custom_components.electricity_prices.api.tibber.provider import ElectricityPricesTibberProvider as TibberProvider
from custom_components.electricity_prices.binary_sensor import definitions as binary_sensor
from custom_components.electricity_prices.config_flow_handler import source_change
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_AUTOMATIC_TAXES,
    CONF_GRID_COMPONENTS,
    CONF_HOME_ID,
    CONF_PROVIDER,
    CONF_TAX_COMPONENTS,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.number import definitions as number
from custom_components.electricity_prices.sensor import definitions as sensor
from custom_components.electricity_prices.switch import definitions as switch
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
    OperationNotAllowed,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry
from tests.fees_question import answer_fees
from tests.test_smard import serve_smard

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

MY_PRICE = "sensor.my_price"


@pytest.fixture(autouse=True)
def stored_files(hass_storage: dict[str, Any]) -> Iterator[None]:
    """Let setup find the storage files of homes that are gone, which the test storage does not put on disk."""

    def stored(_hass: HomeAssistant, entry_id: str) -> set[str]:
        return {key.partition(f"{entry_id}_")[2] for key in hass_storage if f"{entry_id}_" in key}

    with patch.object(integration, "_stored_subentry_ids", stored):
        yield


@pytest.fixture(autouse=True)
def exchange_prices(aioclient_mock: AiohttpClientMocker) -> None:
    """Answer SMARD. Before the first setup, which creates the HTTP session the mock replaces."""
    serve_smard(aioclient_mock, datetime(2026, 12, 23, tzinfo=ZoneInfo("Europe/Berlin")), [100.0] * (7 * 96))


@pytest.fixture
async def exchange(hass: HomeAssistant, init_integration: MockConfigEntry) -> AsyncIterator[ConfigEntry]:
    """Add SMARD beside the Tibber account, without a home, the way a user who is about to move one does."""
    hass.config.country = "DE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert result["step_id"] == "zones"
    [key] = result["data_schema"].schema
    assert key.description == {"suggested_value": []}
    result = await flow.async_configure(result["flow_id"], {"homes": []})
    result = await flow.async_configure(result["flow_id"], {"service_1": "smard"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    created = result["result"]
    assert created.state is ConfigEntryState.LOADED
    assert not created.subentries
    yield created
    if hass.config_entries.async_get_entry(created.entry_id):
        await hass.config_entries.async_unload(created.entry_id)


def _customise(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Change what a user can change about the home's device and entities, and return the ID of the disabled one."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    device = _device(hass, entry, f"{entry.unique_id}_{TEST_HOME_ID}")
    area = ar.async_get(hass).async_get_or_create("Cellar")
    devices.async_update_device(device.id, name_by_user="My house", area_id=area.id)

    prefix = f"{entry.unique_id}_{TEST_HOME_ID}"
    price = entities.async_get_entity_id("sensor", DOMAIN, f"{prefix}_current_interval_price")
    entities.async_update_entity(price, new_entity_id=MY_PRICE, name="My price", icon="mdi:cash")
    disabled = entities.async_get_entity_id("sensor", DOMAIN, f"{prefix}_next_interval_price")
    entities.async_update_entity(disabled, disabled_by=er.RegistryEntryDisabler.USER)
    return disabled


def _device(hass: HomeAssistant, entry: ConfigEntry, identifier: str) -> dr.DeviceEntry:
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, identifier), entry.entry_id)
    assert device is not None
    return device


def _registry(hass: HomeAssistant, *entries: ConfigEntry) -> dict[str, tuple[Any, ...]]:
    """Return what has to survive of every entity, by its registry ID."""
    return {
        entity.id: (
            entity.entity_id,
            entity.unique_id,
            entity.name,
            entity.icon,
            entity.disabled_by,
            entity.device_id,
            entity.config_entry_id,
            entity.config_subentry_id,
        )
        for entry in entries
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }


async def _choose_place(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, place: str) -> dict[str, Any]:
    """Open the change of the price source of a home and say where to."""
    subentries = hass.config_entries.subentries
    result = await subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    )
    assert "change_source" in result["menu_options"]
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "change_source"})
    assert result["step_id"] == "change_source"
    return dict(await subentries.async_configure(result["flow_id"], {"source_target": place}))


async def _confirm_page(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ConfigEntry, home_id: str
) -> dict[str, Any]:
    """Go to the last page of the way to another account."""
    result = await _choose_place(hass, entry, subentry_id, f"entry:{target.entry_id}")
    if result["step_id"] == "change_source_home":
        result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"source_home": home_id})
    assert result["step_id"] == "change_source_confirm"
    return dict(result)


async def _finish(hass: HomeAssistant, result: Any) -> dict[str, Any]:
    """Answer the question about fees, and wait for the move."""
    subentries = hass.config_entries.subentries
    result = await answer_fees(subentries, result)
    while result["type"] in (FlowResultType.SHOW_PROGRESS, FlowResultType.SHOW_PROGRESS_DONE):
        await hass.async_block_till_done()
        result = await subentries.async_configure(result["flow_id"])
    await hass.async_block_till_done()
    return dict(result)


async def _move(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ConfigEntry, home_id: str
) -> dict[str, Any]:
    result = await _confirm_page(hass, entry, subentry_id, target, home_id)
    return await _finish(hass, await hass.config_entries.subentries.async_configure(result["flow_id"], {}))


async def _add_view(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Add a time-travel view of a week ago and return its subentry ID."""
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_TIME_TRAVEL), context={"source": SOURCE_USER})
    result = await subentries.async_configure(result["flow_id"], {"virtual_time_offset_mode": "days"})
    result = await subentries.async_configure(result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return next(key for key, value in entry.subentries.items() if value.subentry_type == SUBENTRY_TYPE_TIME_TRAVEL)


async def test_a_home_moves_to_a_price_zone_and_back(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """Entity IDs, names, areas and disabled entities stay, both ways, and the view moves along."""
    tibber = init_integration
    view_id = await _add_view(hass, tibber)
    disabled = _customise(hass, tibber)
    await hass.async_block_till_done()
    home = tibber.subentries[TEST_HOME_SUBENTRY_ID]
    options = {**home.data["options"], "hourly_billing": True}
    hass.config_entries.async_update_subentry(tibber, home, data={**home.data, "options": options})
    await hass.async_block_till_done()
    before = _registry(hass, tibber)
    device_id = _device(hass, tibber, f"{tibber.unique_id}_{TEST_HOME_ID}").id
    title = tibber.subentries[TEST_HOME_SUBENTRY_ID].title

    result = await _confirm_page(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    changes = result["description_placeholders"]["changes"]
    assert "Check your price components" in changes
    assert "Entities without data" in changes
    assert "stays set up without a home" in changes
    assert "currency changes" not in changes
    subentries = hass.config_entries.subentries
    result = await _finish(hass, await subentries.async_configure(result["flow_id"], {}))

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "source_changed"
    assert tibber.state is ConfigEntryState.LOADED
    assert exchange.state is ConfigEntryState.LOADED
    assert not tibber.subentries
    assert not _registry(hass, tibber)
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), tibber.entry_id)

    moved = exchange.subentries[TEST_HOME_SUBENTRY_ID]
    assert moved.title == title
    assert moved.data["options"]["hourly_billing"]
    assert moved.data[CONF_HOME_ID] == moved.unique_id == "DE-LU"
    assert exchange.subentries[view_id].data[CONF_HOME_ID] == "DE-LU"

    device = _device(hass, exchange, f"{exchange.unique_id}_DE-LU")
    assert (device.id, device.name_by_user, device.config_subentry_id) == (device_id, "My house", TEST_HOME_SUBENTRY_ID)
    assert ar.async_get(hass).async_get_area(device.area_id).name == "Cellar"
    view_device = _device(hass, exchange, f"{exchange.unique_id}_DE-LU_{view_id}")
    assert view_device.via_device_id == device_id

    after = _registry(hass, exchange)
    assert before.keys() <= after.keys()
    for key, (entity_id, unique_id, name, icon, disabled_by, on_device, _, subentry_id) in before.items():
        assert after[key][:1] + after[key][2:6] == (entity_id, name, icon, disabled_by, on_device)
        assert after[key][7] == subentry_id
        assert after[key][1].startswith(f"{exchange.unique_id}_DE-LU")
        assert after[key][1].rsplit("_DE-LU", 1)[1] == unique_id.rsplit(f"_{TEST_HOME_ID}", 1)[1]
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown")
    assert er.async_get(hass).async_get(disabled).disabled_by is er.RegistryEntryDisabler.USER
    assert [key for key in hass_storage if f"{exchange.entry_id}_" in key]
    assert not [key for key in hass_storage if f"{tibber.entry_id}_" in key]

    result = await _move(hass, exchange, TEST_HOME_SUBENTRY_ID, tibber, TEST_HOME_ID)

    assert result["reason"] == "source_changed"
    assert not exchange.subentries
    assert {key: value for key, value in _registry(hass, tibber).items() if key in before} == before
    assert _device(hass, tibber, f"{tibber.unique_id}_{TEST_HOME_ID}").id == device_id
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown")
    assert not [key for key in hass_storage if f"{exchange.entry_id}_" in key]


async def test_one_of_two_homes_moves(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    tibber_viewer: dict[str, Any],
    exchange: ConfigEntry,
) -> None:
    """The other home of the account is left as it is, and the account keeps it."""
    tibber = init_integration
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((tibber.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    result = await subentries.async_configure(result["flow_id"], {"home_id": "home-2"})
    await hass.async_block_till_done()
    [cabin] = [key for key, value in tibber.subentries.items() if value.unique_id == "home-2"]
    cabin_before = {key: value for key, value in _registry(hass, tibber).items() if value[7] == cabin}

    result = await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert result["reason"] == "source_changed"
    assert list(tibber.subentries) == [cabin]
    assert _registry(hass, tibber) == cabin_before
    assert list(exchange.subentries) == [TEST_HOME_SUBENTRY_ID]
    assert tibber.state is ConfigEntryState.LOADED


def _fail_setup_of_the_new_source() -> Any:
    original = integration._async_first_refresh  # noqa: SLF001 - The seam where a setup fails for the moved home

    async def refresh(homes: list[Any]) -> None:
        if any(home.coordinator.home_config.provider.key == "exchange" for home in homes):
            raise ConfigEntryNotReady
        await original(homes)

    return patch.object(integration, "_async_first_refresh", refresh)


def _fail_moving_a_device(number: int) -> Any:
    """Fail when the device of that number moves; the second one is that of the view."""
    original = dr.DeviceRegistry.async_update_device
    moves: list[str] = []

    def update(registry: dr.DeviceRegistry, device_id: str, **changes: Any) -> Any:
        if "new_config_entry_id" in changes:
            moves.append(device_id)
            if len(moves) == number:
                raise ValueError(device_id)
        return original(registry, device_id, **changes)

    return patch.object(dr.DeviceRegistry, "async_update_device", update)


@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(_fail_setup_of_the_new_source, id="setup"),
        pytest.param(partial(_fail_moving_a_device, 1), id="first-device"),
        pytest.param(partial(_fail_moving_a_device, 2), id="second-device"),
    ],
)
async def test_a_failure_leaves_the_home_where_it_was(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    failure: Any,
) -> None:
    """Everything is back as it was, and the old home works."""
    tibber = init_integration
    view_id = await _add_view(hass, tibber)
    _customise(hass, tibber)
    await hass.async_block_till_done()
    before = _registry(hass, tibber)
    subentries = {key: (value.unique_id, dict(value.data)) for key, value in tibber.subentries.items()}

    with failure():
        result = await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert result["reason"] == "source_change_failed"
    assert {key: (value.unique_id, dict(value.data)) for key, value in tibber.subentries.items()} == subentries
    assert view_id in tibber.subentries
    assert not exchange.subentries
    assert _registry(hass, tibber) == before
    assert not _registry(hass, exchange)
    assert tibber.state is ConfigEntryState.LOADED
    assert exchange.state is ConfigEntryState.LOADED
    assert _device(hass, tibber, f"{tibber.unique_id}_{TEST_HOME_ID}").name_by_user == "My house"
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown")


async def test_no_prices_at_the_new_source_change_nothing(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """The page stays with the reason."""
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/.*"), status=500)

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["errors"] == {"base": "new_service_error"}
    assert TEST_HOME_SUBENTRY_ID in init_integration.subentries


async def test_without_another_entry_every_source_can_be_signed_in_to(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: AsyncMock
) -> None:
    result = await _open_move_page(hass, init_integration, TEST_HOME_SUBENTRY_ID)

    assert _places(result) == {
        "new:tibber": "Tibber, another account",
        "new:exchange": "Exchange prices",
        "new:octopus_germany": "Octopus Energy Germany",
    }


async def test_a_home_added_while_the_page_was_open_is_not_set_up_twice(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """Only a price zone can be there more than once."""
    tibber = init_integration
    await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    page = await _confirm_page(hass, exchange, TEST_HOME_SUBENTRY_ID, tibber, TEST_HOME_ID)
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((tibber.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    await subentries.async_configure(result["flow_id"], {CONF_HOME_ID: TEST_HOME_ID})
    await hass.async_block_till_done()

    result = await subentries.async_configure(page["flow_id"], {})
    await hass.async_block_till_done()

    assert result["reason"] == "source_home_taken"
    assert len(tibber.subentries) == 1
    assert list(exchange.subentries) == [TEST_HOME_SUBENTRY_ID]
    assert exchange.state is ConfigEntryState.LOADED


async def _add_zone(hass: HomeAssistant, entry: ConfigEntry, zone: str) -> str:
    """Add a price zone as a home and return its subentry ID."""
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    result = await answer_fees(subentries, await subentries.async_configure(result["flow_id"], {CONF_HOME_ID: zone}))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return next(key for key, value in entry.subentries.items() if value.unique_id == zone)


async def test_a_home_without_prices_goes_back_though_another_keeps_the_entry_up(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """The entry of the new source loads because of its other home, which must not count as success."""
    tibber = init_integration
    other = await _add_zone(hass, exchange, "FR")
    before = _registry(hass, tibber)
    original = ElectricityPricesDataUpdateCoordinator._async_update_data  # noqa: SLF001

    async def fetch(coordinator: ElectricityPricesDataUpdateCoordinator) -> Any:
        if coordinator.home_config.home_id == "DE-LU":
            raise UpdateFailed
        return await original(coordinator)

    with patch.object(ElectricityPricesDataUpdateCoordinator, "_async_update_data", fetch):
        result = await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert result["reason"] == "source_change_failed"
    assert _registry(hass, tibber) == before
    assert list(exchange.subentries) == [other]
    assert tibber.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("change", ["unload", "remove", "reload"])
async def test_a_target_that_changed_while_the_page_was_open_ends_the_flow(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, change: str
) -> None:
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    before = _registry(hass, init_integration)
    if change == "unload":
        await hass.config_entries.async_unload(exchange.entry_id)
    elif change == "remove":
        await hass.config_entries.async_remove(exchange.entry_id)
    else:
        exchange._async_set_state(hass, ConfigEntryState.SETUP_IN_PROGRESS, None)  # noqa: SLF001

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["reason"] == "source_change_not_now"
    assert _registry(hass, init_integration) == before
    assert init_integration.state is ConfigEntryState.LOADED
    if change == "reload":
        exchange._async_set_state(hass, ConfigEntryState.LOADED, None)  # noqa: SLF001


async def test_the_old_entry_is_set_up_again_even_when_taking_back_fails(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """Unloading the new source raises both times; the home is back nevertheless."""
    tibber = init_integration
    before = _registry(hass, tibber)
    original = hass.config_entries.async_unload

    async def unload(entry_id: str) -> bool:
        if entry_id == exchange.entry_id:
            raise OperationNotAllowed
        return await original(entry_id)

    with patch.object(hass.config_entries, "async_unload", unload):
        result = await _move(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert result["reason"] == "source_change_failed"
    assert tibber.state is ConfigEntryState.LOADED
    assert _registry(hass, tibber) == before


async def test_a_second_copy_of_the_home_is_never_replaced(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    zone = home_subentry(home_id="FR", home={"timezone": "Europe/Paris", "country": "FR"})
    copy = ConfigSubentry(
        data=MappingProxyType(dict(zone["data"])),
        subentry_id=TEST_HOME_SUBENTRY_ID,
        subentry_type=SUBENTRY_TYPE_HOME,
        title="Copy",
        unique_id="FR",
    )
    hass.config_entries.async_add_subentry(exchange, copy)
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["reason"] == "source_change_interrupted"
    assert exchange.subentries[TEST_HOME_SUBENTRY_ID].title == "Copy"


def _zone_entry(hass: HomeAssistant, key: str | None = None) -> MockConfigEntry:
    """Return a SMARD entry that has the home of ``config_entry`` as a price zone."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="exchange_x",
        data={
            CONF_PROVIDER: "exchange",
            CONF_SERVICES: ["smard"],
            CONF_ACCOUNT_ID: "x",
            CONF_ACCOUNT_NAME: "",
        },
        subentries_data=[home_subentry(home_id="DE-LU", key=key, home={"timezone": "Europe/Berlin", "country": "DE"})],
    )
    entry.add_to_hass(hass)
    return entry


def _register(hass: HomeAssistant, entry: ConfigEntry, prefix: str, device_entry: ConfigEntry | None = None) -> Any:
    """Register the home's device in an entry and its price entity, which may be in another one."""
    device_entry = device_entry or entry
    home_id = prefix.rsplit("_", 1)[1]
    device_prefix = (
        prefix
        if device_entry is entry
        else f"{device_entry.unique_id}_{TEST_HOME_ID if 'tibber' in device_entry.unique_id else home_id}"
    )
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=device_entry.entry_id,
        config_subentry_id=TEST_HOME_SUBENTRY_ID,
        identifiers={(DOMAIN, device_prefix)},
    )
    entity = er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{prefix}_current_interval_price",
        config_entry=entry,
        config_subentry_id=TEST_HOME_SUBENTRY_ID,
        device_id=device.id,
        translation_key="current_interval_price",
    )
    return device, entity


def _drop_subentries(entry: ConfigEntry) -> None:
    """Take the subentries away as if only the config entries were saved: removing them would clear the registries."""
    object.__setattr__(entry, "subentries", MappingProxyType({}))


@pytest.mark.parametrize(
    ("in_config", "entities", "device", "keeper"),
    [
        pytest.param("both", "tibber", "tibber", "tibber", id="two-copies-nothing-moved"),
        pytest.param("both", "zone", "tibber", "zone", id="two-copies-entities-moved"),
        pytest.param("both", "zone", "zone", "zone", id="two-copies-all-moved"),
        pytest.param("zone", "tibber", "tibber", "zone", id="config-saved-registries-not"),
        pytest.param("tibber", "zone", "zone", "tibber", id="taken-back-registries-not"),
        pytest.param("zone", "zone", "tibber", "zone", id="device-registry-behind"),
    ],
)
async def test_an_interrupted_change_is_finished_at_the_next_start(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: AsyncMock,
    in_config: str,
    entities: str,
    device: str,
    keeper: str,
) -> None:
    """The home comes together in one entry, with what the user set."""
    config_entry.add_to_hass(hass)
    entries = {"tibber": config_entry, "zone": _zone_entry(hass)}
    prefixes = {"tibber": f"{config_entry.unique_id}_{TEST_HOME_ID}", "zone": f"{entries['zone'].unique_id}_DE-LU"}
    registered, entity = _register(hass, entries[entities], prefixes[entities], entries[device])
    er.async_get(hass).async_update_entity(entity.entity_id, new_entity_id=MY_PRICE)
    dr.async_get(hass).async_update_device(registered.id, name_by_user="My house")
    if in_config != "both":
        _drop_subentries(entries["zone" if in_config == "tibber" else "tibber"])

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    kept = entries[keeper]
    assert [entry for entry in entries.values() if entry.subentries] == [kept]
    after = er.async_get(hass).async_get(MY_PRICE)
    assert after is not None
    assert (after.config_entry_id, after.unique_id) == (kept.entry_id, f"{prefixes[keeper]}_current_interval_price")
    assert _device(hass, kept, prefixes[keeper]).id == registered.id
    assert _device(hass, kept, prefixes[keeper]).name_by_user == "My house"
    for entry in entries.values():
        await hass.config_entries.async_unload(entry.entry_id)


async def test_an_interrupted_change_of_a_further_home_in_a_zone_is_finished(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """The unique IDs get the key of the home, not the code of its zone, which another home has."""
    config_entry.add_to_hass(hass)
    zone = _zone_entry(hass, key="DE-LU_2")
    prefix = f"{config_entry.unique_id}_{TEST_HOME_ID}"
    registered, entity = _register(hass, config_entry, prefix)
    er.async_get(hass).async_update_entity(entity.entity_id, new_entity_id=MY_PRICE)
    _drop_subentries(config_entry)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    after = er.async_get(hass).async_get(MY_PRICE)
    assert after is not None
    assert after.unique_id == f"{zone.unique_id}_DE-LU_2_current_interval_price"
    assert _device(hass, zone, f"{zone.unique_id}_DE-LU_2").id == registered.id
    for entry in (config_entry, zone):
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("first", ["tibber", "zone"])
async def test_of_two_copies_the_older_one_stays(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, freezer: Any, first: str
) -> None:
    """Both hold as many entries; what the user customised is what was registered first."""
    config_entry.add_to_hass(hass)
    entries = {"tibber": config_entry, "zone": _zone_entry(hass)}
    prefixes = {"tibber": f"{config_entry.unique_id}_{TEST_HOME_ID}", "zone": f"{entries['zone'].unique_id}_DE-LU"}
    device, entity = _register(hass, entries[first], prefixes[first])
    er.async_get(hass).async_update_entity(entity.entity_id, new_entity_id=MY_PRICE)
    freezer.tick(60)
    second = "zone" if first == "tibber" else "tibber"
    _register(hass, entries[second], prefixes[second])

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    assert [entry for entry in entries.values() if entry.subentries] == [entries[first]]
    assert er.async_get(hass).async_get(MY_PRICE).unique_id == f"{prefixes[first]}_current_interval_price"
    assert _device(hass, entries[first], prefixes[first]).id == device.id
    for entry in entries.values():
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("days_old", [1, 2])
async def test_prices_of_earlier_days_alone_are_no_prices(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, days_old: int
) -> None:
    """A source may send more than asked for, so what counts is a price for now."""
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    original = ExchangeProvider.async_get_prices

    async def earlier(provider: Any, home: Any, start: datetime, end: datetime) -> Any:
        return [
            replace(price, start=price.start - timedelta(days=days_old), end=price.end - timedelta(days=days_old))
            for price in await original(provider, home, start, end)
        ]

    with patch.object(ExchangeProvider, "async_get_prices", earlier):
        result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["errors"] == {"base": "no_prices"}
    assert TEST_HOME_SUBENTRY_ID in init_integration.subentries


async def test_a_new_source_without_a_price_for_now_after_setup_is_taken_back(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    before = _registry(hass, init_integration)

    with patch.object(ElectricityPricesDataUpdateCoordinator, "get_current_interval", return_value=None):
        result = await _move(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    assert result["reason"] == "source_change_failed"
    assert _registry(hass, init_integration) == before


async def test_an_account_that_is_not_loaded_is_not_offered(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    await hass.config_entries.async_unload(exchange.entry_id)

    result = await _open_move_page(hass, init_integration, TEST_HOME_SUBENTRY_ID)

    # Nor are exchange prices offered as new, as their one entry is there
    assert set(_places(result)) == {"new:tibber", "new:octopus_germany"}


async def test_the_page_says_when_the_exchange_price_is_gone(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """Parts that are the same on both sides are not listed for it."""
    with patch.object(
        ExchangeProvider, "price_basis", return_value=TibberProvider.price_basis("DE").__class__(includes=ALL_PARTS)
    ):
        result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    changes = result["description_placeholders"]["changes"]
    assert "No exchange price any more" in changes
    assert "Check your price components" not in changes


async def test_a_source_that_cannot_unload_ends_the_flow(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """The home's own entry is being set up when the user confirms."""
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    init_integration._async_set_state(hass, ConfigEntryState.SETUP_IN_PROGRESS, None)  # noqa: SLF001

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["reason"] == "source_change_not_now"
    assert not exchange.subentries
    init_integration._async_set_state(hass, ConfigEntryState.LOADED, None)  # noqa: SLF001


async def test_an_account_that_does_not_answer_is_named(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    with patch.object(source_change, "async_check_credentials", AsyncMock(return_value=(None, "connection"))):
        result = await _choose_place(hass, init_integration, TEST_HOME_SUBENTRY_ID, f"entry:{exchange.entry_id}")

    assert result["step_id"] == "change_source"
    assert result["errors"] == {"base": "new_connection"}


def _places(result: dict[str, Any]) -> dict[str, str]:
    [selector] = result["data_schema"].schema.values()
    return {option["value"]: option["label"] for option in selector.config["options"]}


async def _open_move_page(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dict[str, Any]:
    context = {"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    result = await hass.config_entries.subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context=context)
    return dict(
        await hass.config_entries.subentries.async_configure(result["flow_id"], {"next_step_id": "change_source"})
    )


@pytest.fixture
async def zone_home(hass: HomeAssistant, exchange: ConfigEntry) -> str:
    """Give the entry of exchange prices a home, and return its subentry ID. Tibber's only home is in use."""
    await _add_zone(hass, exchange, "DE-LU")
    [subentry_id] = exchange.subentries
    return subentry_id


async def test_the_account_is_not_asked_each_time_it_is_chosen(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, zone_home: str
) -> None:
    """A home may be new, so the account is asked, but not more than once in a few minutes."""
    ask = AsyncMock(wraps=source_change.async_check_credentials)

    with patch.object(source_change, "async_check_credentials", ask):
        for _ in range(3):
            result = await _choose_place(hass, exchange, zone_home, f"entry:{init_integration.entry_id}")

    assert result["step_id"] == "change_source_confirm"
    assert ask.await_count == 1


@pytest.mark.parametrize("another_free", [False, True], ids=["all-in-use", "one-free"])
async def test_a_home_that_is_new_at_the_account_is_offered(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    zone_home: str,
    tibber_viewer: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    another_free: bool,
) -> None:
    """A few minutes after the page was last opened, also while another home is free."""
    first = tibber_viewer["homes"][0]
    if another_free:
        tibber_viewer["homes"].append({**first, "id": "old", "appNickname": "Old"})
    tibber = f"entry:{init_integration.entry_id}"
    await _choose_place(hass, exchange, zone_home, tibber)
    tibber_viewer["homes"].append({**first, "id": "new", "appNickname": "New"})

    freezer.tick(timedelta(minutes=6))
    result = await _choose_place(hass, exchange, zone_home, tibber)

    assert result["step_id"] == "change_source_home"
    [selector] = result["data_schema"].schema.values()
    assert any("New" in option["label"] for option in selector.config["options"])


@pytest.mark.parametrize("free", [False, True], ids=["all-in-use", "one-free"])
async def test_what_was_known_stands_in_for_a_source_that_refuses(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    zone_home: str,
    tibber_viewer: dict[str, Any],
    free: bool,
) -> None:
    """With a note that says so."""
    if free:
        tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "old", "appNickname": "Old"})
        await init_integration.runtime_data.homes[TEST_HOME_SUBENTRY_ID].coordinator.refresh_user_data()
    with patch.object(source_change, "async_check_credentials", AsyncMock(return_value=(None, "rate_limited"))):
        result = await _choose_place(hass, exchange, zone_home, f"entry:{init_integration.entry_id}")

    said = result["description_placeholders"]["note"]
    assert "Tibber: could not be asked (it is limiting requests right now), so this is what was last known" in said


async def test_an_account_nothing_is_known_about_keeps_the_list_open(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, zone_home: str
) -> None:
    for home in init_integration.runtime_data.homes.values():
        home.coordinator._price_data_manager._account = None  # noqa: SLF001 - As before the account was ever read.

    with patch.object(source_change, "async_check_credentials", AsyncMock(return_value=(None, "rate_limited"))):
        result = await _choose_place(hass, exchange, zone_home, f"entry:{init_integration.entry_id}")

    assert result["step_id"] == "change_source"
    assert result["errors"] == {"base": "new_rate_limited"}


@pytest.mark.parametrize(
    ("error", "shown"),
    [
        pytest.param(ElectricityPricesApiClientAuthenticationError("x"), "new_auth", id="rejected"),
        pytest.param(ElectricityPricesApiClientRateLimitError(60), "new_rate_limited", id="rate-limit"),
        pytest.param(ElectricityPricesApiClientUnreachableError("x"), "new_connection", id="unreachable"),
        pytest.param(ElectricityPricesApiClientTransientError("x"), "new_service_error", id="error"),
    ],
)
async def test_the_confirmation_says_what_is_wrong_with_the_new_source(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    error: Exception,
    shown: str,
) -> None:
    result = await _confirm_page(hass, init_integration, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")

    with patch.object(exchange.runtime_data.price_source, "async_get_prices", AsyncMock(side_effect=error)):
        result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})

    assert result["errors"] == {"base": shown}


def test_the_translation_key_of_every_entity_is_its_key() -> None:
    """Finishing an interrupted move builds unique IDs from the translation key the registry holds."""
    modules = (sensor, binary_sensor, number, switch)
    descriptions = [
        value
        for module in modules
        for group in vars(module).values()
        if isinstance(group, tuple)
        for value in group
        if isinstance(value, EntityDescription)
    ]
    assert descriptions
    assert [item.key for item in descriptions if item.translation_key != item.key] == []


GRID_FEE = {"kind": "grid_fee", "value": 0.1}
VAT = {"kind": "vat", "value": 19}


@pytest.mark.parametrize(
    ("saved", "asked", "automatic"),
    [
        pytest.param({}, True, True, id="never-saved"),
        pytest.param({CONF_GRID_COMPONENTS: [], CONF_TAX_COMPONENTS: [VAT]}, True, False, id="only-own-taxes"),
        pytest.param({CONF_GRID_COMPONENTS: [GRID_FEE]}, True, True, id="taxes-never-settled"),
        pytest.param({CONF_GRID_COMPONENTS: [GRID_FEE], CONF_TAX_COMPONENTS: [VAT]}, False, False, id="own-amounts"),
        pytest.param({CONF_GRID_COMPONENTS: [GRID_FEE], CONF_AUTOMATIC_TAXES: True}, False, True, id="automatic"),
    ],
)
async def test_a_move_to_exchange_prices_asks_for_fees_where_none_are_entered(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    saved: dict[str, Any],
    asked: bool,
    automatic: bool,
) -> None:
    """The answer moves with the home; what was entered is not asked for again."""
    tibber = init_integration
    home = tibber.subentries[TEST_HOME_SUBENTRY_ID]
    if saved:
        options = {**home.data["options"], **saved}
        hass.config_entries.async_update_subentry(tibber, home, data={**home.data, "options": options})
        await hass.async_block_till_done()
    subentries = hass.config_entries.subentries
    result = await _confirm_page(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    result = await subentries.async_configure(result["flow_id"], {})

    if asked:
        assert result["step_id"] == "fees"
        assert not exchange.subentries
        assert "moves to Exchange prices once you have answered" in result["description_placeholders"]["note"]
        result = await subentries.async_configure(result["flow_id"], {"next_step_id": "fees_components"})
        assert all(field in result["data_schema"].schema for field in ("supplier_components", "grid_components"))
        assert ("tax_components" in result["data_schema"].schema) is not automatic
        assert "moves to Exchange prices" in result["description_placeholders"]["note"]
        result = await subentries.async_configure(
            result["flow_id"],
            {"grid_components": [GRID_FEE], "hourly_billing": False} | ({} if automatic else {"tax_components": [VAT]}),
        )
    result = await _finish(hass, result)

    assert result["reason"] == "source_changed"
    [moved] = exchange.subentries.values()
    assert [part["value"] for part in moved.data["options"][CONF_GRID_COMPONENTS]] == [0.1]
    assert bool(moved.data["options"].get(CONF_AUTOMATIC_TAXES)) is automatic
