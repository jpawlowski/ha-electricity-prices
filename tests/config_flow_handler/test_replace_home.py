"""A home that moves to a source where it is set up already replaces the one there."""

from collections.abc import AsyncIterator
from types import MappingProxyType
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

import custom_components.electricity_prices as integration
from custom_components.electricity_prices.const import (
    CONF_HOME_ID,
    CONF_HOME_KEY,
    CONF_REPLACED,
    CONF_REPLACING,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID
from tests.test_octopus_germany import CREDENTIALS, GO, OctopusServer, agreement, malo, place, server

from .test_source_change import (
    _add_view,
    _add_zone,
    _choose_place,
    _confirm_page,
    _fail_moving_a_device,
    _finish,
    _register,
    _registry,
    _zone_entry,
    exchange,
    exchange_prices,
    stored_files,
)

__all__ = ["exchange", "exchange_prices", "server", "stored_files"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

MALO = "10000000001"
# A setting of a number and of a switch, which override the options of a home
NUMBER_KEY = "best_price_flex_override"
SWITCH_KEY = "best_price_enable_relaxation_override"


@pytest.fixture
async def octopus(hass: HomeAssistant, server: OctopusServer) -> AsyncIterator[ConfigEntry]:
    """An account at Octopus with its only home set up."""
    server.accounts["A-1"] = [place(malo(agreement(GO)))]
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "octopus_germany"})
    result = await flow.async_configure(result["flow_id"], CREDENTIALS)
    result = await flow.async_configure(result["flow_id"], {"homes": [MALO]})
    assert result.get("type") is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    yield result["result"]  # type: ignore[typeddict-item] - A created entry has it
    await hass.config_entries.async_unload(result["result"].entry_id)  # type: ignore[typeddict-item] - A created entry has it


def _entities(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dict[str, er.RegistryEntry]:
    """Return the entities of a home itself by their translation key."""
    return {
        entity.translation_key: entity
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.config_subentry_id == subentry_id and entity.translation_key
    }


async def _set_up_settings(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, *, flex: float, relaxation: bool
) -> tuple[str, str]:
    """Change the settings of a home on its number and switch entities, and return their IDs."""
    registry = er.async_get(hass)
    entities = _entities(hass, entry, subentry_id)
    number = next(
        value for key, value in entities.items() if value.domain == "number" and "flex" in key and "best" in key
    )
    switch = next(value for key, value in entities.items() if value.domain == "switch" and "best" in key)
    for entity in (number, switch):
        registry.async_update_entity(entity.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await hass.services.async_call("number", "set_value", {"entity_id": number.entity_id, "value": flex}, blocking=True)
    service = "turn_on" if relaxation else "turn_off"
    await hass.services.async_call("switch", service, {"entity_id": switch.entity_id}, blocking=True)
    await hass.async_block_till_done()
    return number.entity_id, switch.entity_id


async def _replace(
    hass: HomeAssistant, entry: ConfigEntry, subentry_id: str, target: ConfigEntry, home_id: str
) -> dict[str, Any]:
    page = await _confirm_page(hass, entry, subentry_id, target, home_id)
    result = await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})
    return await _finish(hass, result)


def _left_of(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> list[Any]:
    return [
        item
        for item in (
            *er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id),
            *dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id),
        )
        if item.config_subentry_id == subentry_id
    ]


async def test_a_home_that_is_set_up_is_offered_and_marked(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    await init_integration.runtime_data.homes[TEST_HOME_SUBENTRY_ID].coordinator.refresh_user_data()

    result = await _choose_place(hass, exchange, zone, f"entry:{init_integration.entry_id}")

    assert result["step_id"] == "change_source_home"
    [selector] = result["data_schema"].schema.values()
    marked, free = (option["label"] for option in selector.config["options"])
    assert "already set up as" in marked
    assert init_integration.subentries[TEST_HOME_SUBENTRY_ID].title in marked
    assert free == "Cabin"


async def test_the_warning_says_what_goes_and_needs_a_tick(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    await _add_view(hass, tibber)
    price = _entities(hass, tibber, TEST_HOME_SUBENTRY_ID)["current_interval_price"].entity_id
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "alias": "Charge the car",
                "triggers": {"trigger": "state", "entity_id": price},
                "actions": [],
            }
        },
    )
    before = _registry(hass, tibber, exchange)
    count = len(er.async_entries_for_config_entry(er.async_get(hass), tibber.entry_id))

    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)

    changes = page["description_placeholders"]["changes"]
    assert "will be removed" in changes
    assert f"Entities: {count}." in changes
    assert "Time-travel views: 1." in changes
    assert "Used by:** Charge the car." in changes

    result = await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": False})

    assert result["errors"] == {"confirm_replace": "confirm_replace_required"}
    assert _registry(hass, tibber, exchange) == before


@pytest.mark.timeout(40)  # sets up two sources with a view each, twice
@pytest.mark.parametrize("direction", ["tibber-to-octopus", "octopus-to-tibber", "zone-to-tibber"])
async def test_the_moved_home_keeps_its_own_and_the_other_one_goes(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    octopus: ConfigEntry,
    hass_storage: dict[str, Any],
    direction: str,
) -> None:
    tibber = init_integration
    if direction == "zone-to-tibber":
        source, source_id = exchange, await _add_zone(hass, exchange, "DE-LU")
        target, home_id = tibber, TEST_HOME_ID
    else:
        source, target = (tibber, octopus) if direction == "tibber-to-octopus" else (octopus, tibber)
        [source_id] = [key for key, value in source.subentries.items() if value.subentry_type == SUBENTRY_TYPE_HOME]
        home_id = MALO if target is octopus else TEST_HOME_ID
    [gone] = [key for key, value in target.subentries.items() if value.subentry_type == SUBENTRY_TYPE_HOME]
    view_id = await _add_view(hass, source)
    gone_view = await _add_view(hass, target)
    number, switch = await _set_up_settings(hass, source, source_id, flex=23, relaxation=False)
    other_number, other_switch = await _set_up_settings(hass, target, gone, flex=11, relaxation=True)
    area = ar.async_get(hass).async_get_or_create("Cellar")
    [device] = [
        device
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), source.entry_id)
        if device.config_subentry_id == source_id
    ]
    dr.async_get(hass).async_update_device(device.id, name_by_user="My house", area_id=area.id)
    own = {key: value for key, value in _registry(hass, source).items() if value[7] in (source_id, view_id)}
    others = [value[0] for value in _registry(hass, target).values()]

    result = await _replace(hass, source, source_id, target, home_id)

    assert result["reason"] == "source_changed"
    assert set(target.subentries) == {source_id, view_id}
    assert not {source_id, view_id} & set(source.subentries)
    moved = target.subentries[source_id]
    assert moved.data[CONF_HOME_ID] == home_id
    assert moved.data[CONF_HOME_KEY].startswith(f"{home_id}_")
    assert CONF_REPLACING not in moved.data
    after = _registry(hass, target)
    assert {key: (value[0], value[2], value[5]) for key, value in own.items()} == {
        key: (value[0], value[2], value[5]) for key, value in after.items() if key in own
    }
    registry = er.async_get(hass)
    assert not [entity_id for entity_id in others if registry.async_get(entity_id)]
    assert not _left_of(hass, target, gone)
    assert not _left_of(hass, target, gone_view)
    assert not [key for key in hass_storage if gone in key or gone_view in key]
    moved_device = dr.async_get(hass).async_get(device.id)
    assert moved_device is not None
    assert (moved_device.name_by_user, moved_device.area_id) == ("My house", area.id)
    assert hass.states.get(number).state in ("23", "23.0")
    assert hass.states.get(switch).state == "off"
    assert hass.states.get(other_number) is None
    assert hass.states.get(other_switch) is None
    assert target.state is ConfigEntryState.LOADED
    assert source.state is ConfigEntryState.LOADED
    moved_home = target.runtime_data.homes[source_id].coordinator
    assert moved_home.get_current_interval()
    overrides = {key: value for section in moved_home.get_active_overrides().values() for key, value in section.items()}
    assert 23 in overrides.values()
    assert False in overrides.values()


def _fail_setup_once(entry: ConfigEntry) -> Any:
    """Fail the setup of an entry the first time, which is the one of the change."""
    original = integration._async_first_refresh  # noqa: SLF001 - The seam where a setup fails
    failed: list[bool] = []

    async def refresh(homes: list[Any]) -> None:
        if not failed and homes[0].coordinator.config_entry.entry_id == entry.entry_id:
            failed.append(True)
            raise ConfigEntryNotReady
        await original(homes)

    return patch.object(integration, "_async_first_refresh", refresh)


@pytest.mark.parametrize("failure", ["setup", "first-device", "second-device"])
async def test_a_failure_leaves_both_homes(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, failure: str
) -> None:
    tibber = init_integration
    zone = await _add_zone(hass, exchange, "DE-LU")
    await _add_view(hass, exchange)
    await _add_view(hass, tibber)
    before = _registry(hass, tibber, exchange)
    subentries = [{key: dict(value.data) for key, value in entry.subentries.items()} for entry in (tibber, exchange)]
    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)
    failing = {
        "setup": lambda: _fail_setup_once(tibber),
        "first-device": lambda: _fail_moving_a_device(1),
        "second-device": lambda: _fail_moving_a_device(2),
    }[failure]

    with failing():
        result = await _finish(
            hass, await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})
        )

    assert result["reason"] == "source_change_failed"
    assert [
        {key: dict(value.data) for key, value in entry.subentries.items()} for entry in (tibber, exchange)
    ] == subentries
    assert _registry(hass, tibber, exchange) == before
    assert tibber.state is ConfigEntryState.LOADED
    assert exchange.state is ConfigEntryState.LOADED


async def test_a_view_added_while_the_page_was_open_is_shown_first(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    page = await _confirm_page(hass, exchange, zone, init_integration, TEST_HOME_ID)
    await _add_view(hass, init_integration)

    result = await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})

    assert result["errors"] == {"base": "source_replaced_changed"}
    assert "Time-travel views: 1." in result["description_placeholders"]["changes"]
    assert TEST_HOME_SUBENTRY_ID in init_integration.subentries
    assert zone in exchange.subentries


async def test_a_home_removed_while_the_page_was_open_ends_the_flow(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    page = await _confirm_page(hass, exchange, zone, init_integration, TEST_HOME_ID)
    hass.config_entries.async_remove_subentry(init_integration, TEST_HOME_SUBENTRY_ID)
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})

    assert result["reason"] == "source_replaced_changed"
    assert zone in exchange.subentries


async def test_a_home_that_goes_while_the_entries_unload_is_taken_back(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    page = await _confirm_page(hass, exchange, zone, init_integration, TEST_HOME_ID)
    original = hass.config_entries.async_unload

    async def unload(entry_id: str) -> bool:
        done = await original(entry_id)
        if entry_id == init_integration.entry_id and TEST_HOME_SUBENTRY_ID in init_integration.subentries:
            hass.config_entries.async_remove_subentry(init_integration, TEST_HOME_SUBENTRY_ID)
        return done

    with patch.object(hass.config_entries, "async_unload", AsyncMock(side_effect=unload)):
        result = await _finish(
            hass, await hass.config_entries.subentries.async_configure(page["flow_id"], {"confirm_replace": True})
        )

    assert result["reason"] == "source_replaced_changed"
    assert list(exchange.subentries) == [zone]


def _config_entries(hass: HomeAssistant, config_entry: MockConfigEntry, marker: str) -> tuple[Any, Any]:
    """
    Return the two entries of a replacement in the middle of it.

    The home moves from the zone entry to Tibber, where ``old-home`` gives way.
    """
    tibber = config_entry
    zone = _zone_entry(hass)
    tibber.add_to_hass(hass)
    hass.config_entries.async_remove_subentry(tibber, TEST_HOME_SUBENTRY_ID)
    source = zone.subentries[TEST_HOME_SUBENTRY_ID]
    moved = {**source.data, CONF_HOME_ID: TEST_HOME_ID, CONF_HOME_KEY: f"{TEST_HOME_ID}_2", marker: "old-home"}
    for subentry_id, data, key in (
        ("old-home", {**source.data, CONF_HOME_ID: TEST_HOME_ID}, TEST_HOME_ID),
        (TEST_HOME_SUBENTRY_ID, moved, f"{TEST_HOME_ID}_2"),
    ):
        hass.config_entries.async_add_subentry(
            tibber,
            ConfigSubentry(
                data=MappingProxyType(data),
                subentry_id=subentry_id,
                subentry_type=SUBENTRY_TYPE_HOME,
                title=key,
                unique_id=key,
            ),
        )
    return tibber, zone


def _register_duplicate(hass: HomeAssistant, tibber: ConfigEntry) -> str:
    """Register the price of the home that gives way, and return its entity ID."""
    return (
        er.async_get(hass)
        .async_get_or_create(
            "sensor",
            DOMAIN,
            f"{tibber.unique_id}_{TEST_HOME_ID}_current_interval_price",
            config_entry=tibber,
            config_subentry_id="old-home",
            translation_key="current_interval_price",
        )
        .entity_id
    )


def _forget(entry: ConfigEntry, subentry_id: str) -> None:
    """Take a subentry away as if only the config entries were saved since: removing it would clear the registries."""
    kept = {key: value for key, value in entry.subentries.items() if key != subentry_id}
    object.__setattr__(entry, "subentries", MappingProxyType(kept))


@pytest.mark.parametrize("moved", [False, True], ids=["registries-not-moved", "registries-moved"])
async def test_a_restart_before_the_new_source_was_confirmed_keeps_both(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, moved: bool
) -> None:
    tibber, zone = _config_entries(hass, config_entry, CONF_REPLACING)
    duplicate = _register_duplicate(hass, tibber)
    prefix = f"{tibber.unique_id}_{TEST_HOME_ID}_2" if moved else f"{zone.unique_id}_DE-LU"
    _, entity = _register(hass, tibber if moved else zone, prefix)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert set(tibber.subentries) == {"old-home"}
    assert set(zone.subentries) == {TEST_HOME_SUBENTRY_ID}
    after = registry.async_get(entity.entity_id)
    assert after is not None
    assert (after.config_entry_id, after.unique_id) == (
        zone.entry_id,
        f"{zone.unique_id}_DE-LU_current_interval_price",
    )
    assert registry.async_get(duplicate)
    for entry in (tibber, zone):
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("moved", [False, True], ids=["registries-behind", "registries-moved"])
async def test_a_restart_after_the_replacement_removes_what_is_left(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, moved: bool
) -> None:
    """The config entries are saved sooner than the registries, which may still hold the home that gave way."""
    tibber, zone = _config_entries(hass, config_entry, CONF_REPLACED)
    duplicate = _register_duplicate(hass, tibber)
    prefix = f"{tibber.unique_id}_{TEST_HOME_ID}_2" if moved else f"{zone.unique_id}_DE-LU"
    _, entity = _register(hass, tibber if moved else zone, prefix)
    _forget(tibber, "old-home")
    _forget(zone, TEST_HOME_SUBENTRY_ID)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert not registry.async_get(duplicate)
    after = registry.async_get(entity.entity_id)
    assert after is not None
    assert (after.config_entry_id, after.unique_id) == (
        tibber.entry_id,
        f"{tibber.unique_id}_{TEST_HOME_ID}_2_current_interval_price",
    )
    assert CONF_REPLACED not in tibber.subentries[TEST_HOME_SUBENTRY_ID].data
    for entry in (tibber, zone):
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("replaced_there", [True, False], ids=["both-at-the-target", "only-the-moved-one"])
async def test_a_restart_after_the_moving_home_was_removed_leaves_one_home(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, replaced_there: bool
) -> None:
    """The old account has no such home any more, so what came from there goes, unless it is all there is."""
    tibber, zone = _config_entries(hass, config_entry, CONF_REPLACING)
    _forget(zone, TEST_HOME_SUBENTRY_ID)
    if not replaced_there:
        _forget(tibber, "old-home")

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    assert set(tibber.subentries) == ({"old-home"} if replaced_there else {TEST_HOME_SUBENTRY_ID})
    assert all(CONF_REPLACING not in each.data for each in tibber.subentries.values())
    for entry in (tibber, zone):
        await hass.config_entries.async_unload(entry.entry_id)
