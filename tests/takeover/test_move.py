"""Moving the homes of tibber_prices here: what stays, what a failure leaves, and what a restart in between does."""

import asyncio
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, nullcontext
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

import custom_components.electricity_prices as integration
from custom_components.electricity_prices import sensor as sensor_platform
from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
)
from custom_components.electricity_prices.const import CONF_HOME_ID, DOMAIN, SUBENTRY_TYPE_BATTERY
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.entity_utils.constant_price import MARKER
from custom_components.electricity_prices.sensor.core import ElectricityPricesSensor
from custom_components.electricity_prices.utils.takeover import (
    async_take_over_into,
    find_old_accounts,
    move,
    resume_takeovers,
    takeover_entry,
)
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_REAUTH,
    ConfigEntries,
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigEntryState,
    ConfigSubentry,
)
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from tests import conftest
from tests.conftest import TEST_HOME_ID, TEST_TOKEN, TEST_USER_ID, home_subentry

from .common import MOMENTS, OLD_DOMAIN, OLD_ENTRY_ID, VIEW_ID, old_entry, old_options, old_view, paused
from .old_integration import NUMBER, SENSORS, old_integration

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

PREFIX = f"tibber_{TEST_USER_ID}_{TEST_HOME_ID}"
MY_PRICE = "sensor.my_price"


@pytest.fixture(autouse=True)
def stored_files() -> Iterator[None]:
    """There are no storage files of homes that are gone."""
    with patch.object(integration, "_stored_subentry_ids", return_value=set()):
        yield


@pytest.fixture
def installed(hass: HomeAssistant) -> Iterator[None]:
    """Have the old integration on disk."""
    with old_integration(hass):
        yield


@pytest.fixture
async def running(hass: HomeAssistant, installed: None, mock_api: AsyncMock) -> MockConfigEntry:
    """A home of the old integration with a view, running."""
    return await _start_old(hass, old_entry(views=[old_view()]))


@pytest.fixture(autouse=True)
async def unload(hass: HomeAssistant) -> Any:
    """Unload what a test set up, whose timers would outlive it."""
    yield
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED or entry.state is ConfigEntryState.SETUP_RETRY:
            await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _start_old(hass: HomeAssistant, entry: MockConfigEntry) -> MockConfigEntry:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _new_entry(hass: HomeAssistant, user_id: str = TEST_USER_ID) -> MockConfigEntry:
    """Add the entry the assistant would create."""
    [account] = [account for account in find_old_accounts(hass) if account.account_id == user_id]
    assert account.can_be_taken_over
    data, subentries = takeover_entry(account, token=TEST_TOKEN)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Tibber", unique_id=account.unique_id, data=data, subentries_data=subentries
    )
    entry.add_to_hass(hass)
    return entry


async def _take_over(hass: HomeAssistant, user_id: str = TEST_USER_ID) -> MockConfigEntry:
    entry = _new_entry(hass, user_id)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass: HomeAssistant, domain: str, platform: str, unique_id: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, platform, unique_id)
    assert entity_id is not None
    return entity_id


def _customise(hass: HomeAssistant) -> None:
    """Change what a user can change about devices and entities."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    area = ar.async_get(hass).async_get_or_create("Cellar")
    label = lr.async_get(hass).async_create("Energy")
    [home] = [
        device
        for device in dr.async_entries_for_config_entry(devices, OLD_ENTRY_ID)
        if device.config_subentry_id is None
    ]
    devices.async_update_device(home.id, name_by_user="My house", area_id=area.id, labels={label.label_id})
    entities.async_update_entity(
        _entity_id(hass, "sensor", OLD_DOMAIN, f"{OLD_ENTRY_ID}_{SENSORS[0]}"),
        new_entity_id=MY_PRICE,
        name="My price",
        icon="mdi:cash",
        area_id=area.id,
        labels={label.label_id},
        aliases=["power price"],
    )
    entities.async_update_entity_options(MY_PRICE, "conversation", {"should_expose": True})
    entities.async_update_entity(
        _entity_id(hass, "sensor", OLD_DOMAIN, f"{OLD_ENTRY_ID}_{SENSORS[1]}"),
        disabled_by=er.RegistryEntryDisabler.USER,
    )


ENTITY_FIELDS = (
    "entity_id",
    "name",
    "icon",
    "area_id",
    "labels",
    "aliases",
    "options",
    "disabled_by",
    "hidden_by",
    "device_id",
    "created_at",
)
DEVICE_FIELDS = ("name", "name_by_user", "area_id", "labels", "disabled_by", "created_at")
OWNER_FIELDS = ("config_entry_id", "config_subentry_id")


def _registry(hass: HomeAssistant, *entry_ids: str, with_owner: bool = False) -> dict[str, tuple[Any, ...]]:
    """Return what has to survive of every device and entity, by its registry ID."""
    owner = OWNER_FIELDS if with_owner else ()
    result = {}
    for entry_id in entry_ids:
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry_id):
            fields = (*ENTITY_FIELDS, *owner, *(("unique_id", "platform") if with_owner else ()))
            result[entity.id] = tuple(getattr(entity, field) for field in fields)
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id):
            fields = (*DEVICE_FIELDS, *owner, *(("identifiers",) if with_owner else ()))
            result[device.id] = tuple(getattr(device, field) for field in fields)
    return result


def _phases(entry: ConfigEntry) -> dict[str, str] | None:
    """Return the phase of each old entry, or None without a note."""
    note = entry.data.get("takeover")
    return note and {old_id: old["phase"] for old_id, old in note.items()}


async def test_everything_a_user_knows_stays(hass: HomeAssistant, running: MockConfigEntry) -> None:
    """Entities and devices keep their registry IDs with all that hangs on them, and an override its value."""
    hass.config_entries.async_update_entry(running, options=old_options(price_rating_threshold_low=-23))
    _customise(hass)
    override = _entity_id(hass, "number", OLD_DOMAIN, f"{OLD_ENTRY_ID}_{NUMBER}")
    await hass.services.async_call("number", "set_value", {"entity_id": override, "value": 33}, blocking=True)
    await hass.async_block_till_done()
    before = _registry(hass, OLD_ENTRY_ID)

    new = await _take_over(hass)

    assert new.state is ConfigEntryState.LOADED
    after = _registry(hass, new.entry_id)
    assert before.keys() <= after.keys()
    assert {key: after[key] for key in before} == before
    assert _registry(hass, OLD_ENTRY_ID) == {}
    assert running.disabled_by is ConfigEntryDisabler.USER
    assert _phases(new) == {OLD_ENTRY_ID: "moved"}

    entity = er.async_get(hass).async_get(MY_PRICE)
    assert entity is not None
    assert (entity.platform, entity.unique_id) == (DOMAIN, f"{PREFIX}_{SENSORS[0]}")
    assert entity.config_subentry_id == OLD_ENTRY_ID
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown", "1")
    assert float(hass.states.get(override).state) == 33
    view_price = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{PREFIX}_{VIEW_ID}_{SENSORS[0]}")
    assert er.async_get(hass).async_get(view_price).config_subentry_id == VIEW_ID
    assert view_price in {fields[0] for fields in before.values()}
    assert new.subentries[OLD_ENTRY_ID].data["options"]["price_rating_threshold_low"] == -23
    assert find_old_accounts(hass) == []

    home = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, PREFIX), new.entry_id)
    view = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{PREFIX}_{VIEW_ID}"), new.entry_id)
    assert view.via_device_id == home.id
    assert not [entity_id for entity_id in hass.states.async_entity_ids() if entity_id.endswith("_2")]


async def test_a_constant_price_disables_nothing_that_was_taken_over(
    hass: HomeAssistant, running: MockConfigEntry
) -> None:
    """Only entities that are new here may start disabled; those of the old integration are as the user left them."""
    _customise(hass)
    before = _registry(hass, OLD_ENTRY_ID)
    original = conftest._intervals  # noqa: SLF001 - The prices that the API of the tests answers with

    def constant(*args: Any) -> list[dict[str, Any]]:
        return [{**interval, "total": 0.3, "energy": 0.2, "tax": 0.1} for interval in original(*args)]

    with patch.object(conftest, "_intervals", constant):
        new = await _take_over(hass)
        await hass.config_entries.async_reload(new.entry_id)
        await hass.async_block_till_done()

        entities = er.async_entries_for_config_entry(er.async_get(hass), new.entry_id)
        marked = {entity.id for entity in entities if entity.options.get(DOMAIN, {}).get(MARKER)}
        after = _registry(hass, new.entry_id)

    assert marked
    assert not marked & before.keys()
    assert {key: after[key] for key in before} == before


def _failing_unload() -> AbstractContextManager[Any]:
    original = ConfigEntries.async_unload

    async def unload(entries: ConfigEntries, entry_id: str, _lock: bool = True) -> bool:
        return entry_id != OLD_ENTRY_ID and await original(entries, entry_id, _lock)

    return patch.object(ConfigEntries, "async_unload", unload)


def _failing_call(owner: type, name: str, number: int, old_prefix: str) -> AbstractContextManager[Any]:
    """Fail at the call of that number that moves something to the entry here; giving back works."""
    original = getattr(owner, name)
    calls: list[str] = []

    def call(registry: Any, item: str, *args: Any, **changes: Any) -> Any:
        target = changes.get("new_config_entry_id")
        if target and not target.startswith(old_prefix):
            calls.append(item)
            if len(calls) == number:
                raise ValueError(item)
        return original(registry, item, *args, **changes)

    return patch.object(owner, name, call)


def _failing_disable() -> AbstractContextManager[Any]:
    original = ConfigEntries.async_set_disabled_by

    async def disable(entries: ConfigEntries, entry_id: str, disabled_by: ConfigEntryDisabler | None) -> bool:
        result = await original(entries, entry_id, disabled_by)
        if disabled_by:
            raise HomeAssistantError(entry_id)
        return result

    return patch.object(ConfigEntries, "async_set_disabled_by", disable)


def _failing_platforms(platform: Platform = Platform.SENSOR) -> AbstractContextManager[Any]:
    """Fail once the entities of a platform are there."""
    original = ConfigEntries.async_forward_entry_setups

    async def forward(entries: ConfigEntries, entry: ConfigEntry, platforms: Any) -> None:
        await original(entries, entry, platforms)
        if entry.domain == DOMAIN and platform in platforms:
            raise HomeAssistantError(entry.entry_id)

    return patch.object(ConfigEntries, "async_forward_entry_setups", forward)


def _failing_overrides() -> AbstractContextManager[Any]:
    """Fail when the restored settings are applied, with some platforms loaded and others not."""
    return patch.object(
        ElectricityPricesDataUpdateCoordinator, "async_handle_config_override_update", side_effect=HomeAssistantError
    )


_failing_entity = partial(_failing_call, er.EntityRegistry, "async_update_entity_platform")
_failing_device = partial(_failing_call, dr.DeviceRegistry, "async_update_device")
FAILURES = [
    pytest.param(_failing_unload, id="unloading"),
    pytest.param(partial(_failing_entity, 1, OLD_ENTRY_ID), id="first-entity"),
    pytest.param(partial(_failing_entity, 5, OLD_ENTRY_ID), id="fifth-entity"),
    pytest.param(partial(_failing_device, 1, OLD_ENTRY_ID), id="first-device"),
    pytest.param(partial(_failing_device, 2, OLD_ENTRY_ID), id="second-device"),
    pytest.param(_failing_disable, id="disabling"),
    pytest.param(partial(_failing_platforms, Platform.NUMBER), id="setting-platforms"),
    pytest.param(_failing_overrides, id="restored-settings"),
    pytest.param(_failing_platforms, id="platforms"),
]


@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failure_leaves_everything_with_the_old_integration(
    hass: HomeAssistant, running: MockConfigEntry, failure: Callable[[], AbstractContextManager[Any]]
) -> None:
    """The old integration runs as before, and the next attempt works."""
    _customise(hass)
    await hass.async_block_till_done()
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    with failure():
        new = await _take_over(hass)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert new.error_reason_translation_key == "takeover_failed"
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert not er.async_entries_for_config_entry(er.async_get(hass), new.entry_id)
    assert running.disabled_by is None
    assert running.state is ConfigEntryState.LOADED
    assert hass.states.get(MY_PRICE).state == "1"
    assert _phases(new) == {OLD_ENTRY_ID: "pending"}

    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert before.keys() <= _registry(hass, new.entry_id).keys()
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "1")


@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failure_leaves_a_disabled_home_disabled(
    hass: HomeAssistant, running: MockConfigEntry, failure: Callable[[], AbstractContextManager[Any]]
) -> None:
    await hass.config_entries.async_set_disabled_by(OLD_ENTRY_ID, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    with failure():
        new = await _take_over(hass)

    # A home that is disabled already is not disabled again, so that this step cannot fail
    assert running.disabled_by is ConfigEntryDisabler.USER
    assert running.state is ConfigEntryState.NOT_LOADED
    kept = _registry(hass, OLD_ENTRY_ID, new.entry_id, with_owner=True).keys()
    assert before.keys() <= kept


async def test_a_disabled_home_runs_here(hass: HomeAssistant, running: MockConfigEntry) -> None:
    """What only the disabled entry had switched off is on again; what the user disabled stays off."""
    _customise(hass)
    before = _registry(hass, OLD_ENTRY_ID)
    await hass.config_entries.async_set_disabled_by(OLD_ENTRY_ID, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()

    new = await _take_over(hass)

    after = _registry(hass, new.entry_id)
    assert {key: after[key] for key in before} == before
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "1")


async def test_an_entity_that_cannot_return_is_not_lost(hass: HomeAssistant, running: MockConfigEntry) -> None:
    """Its device stays with it, because Home Assistant would remove it when the device leaves."""
    _customise(hass)
    await hass.async_block_till_done()
    before = _registry(hass, OLD_ENTRY_ID)
    original = er.EntityRegistry.async_update_entity_platform

    def update(registry: er.EntityRegistry, entity_id: str, platform: str, **changes: Any) -> Any:
        if platform == OLD_DOMAIN and entity_id == MY_PRICE:
            raise ValueError(entity_id)
        return original(registry, entity_id, platform, **changes)

    with patch.object(er.EntityRegistry, "async_update_entity_platform", update), _failing_disable():
        new = await _take_over(hass)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert er.async_get(hass).async_get(MY_PRICE).platform == DOMAIN

    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    after = _registry(hass, new.entry_id)
    assert {key: after[key][0] for key in before} == {key: fields[0] for key, fields in before.items()}
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "1")


async def test_entities_that_stay_loaded_keep_the_takeover(hass: HomeAssistant, running: MockConfigEntry) -> None:
    """They could not go back, so nothing does, and the next setup goes on from there."""
    _customise(hass)
    await hass.async_block_till_done()
    before = _registry(hass, OLD_ENTRY_ID)

    with _failing_platforms(), patch.object(move, "entity_sources", return_value={MY_PRICE: {}}):
        new = await _take_over(hass)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert before.keys() <= _registry(hass, new.entry_id).keys()
    assert _phases(new) == {OLD_ENTRY_ID: "moved"}
    assert running.disabled_by is ConfigEntryDisabler.USER

    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "1")


@pytest.mark.parametrize(
    ("error", "state", "reauth"),
    [
        pytest.param(
            ElectricityPricesApiClientAuthenticationError("no"), ConfigEntryState.SETUP_ERROR, True, id="token-rejected"
        ),
        pytest.param(
            ElectricityPricesApiClientCommunicationError("no"), ConfigEntryState.SETUP_RETRY, False, id="unreachable"
        ),
    ],
)
async def test_without_prices_here_nothing_is_touched(
    hass: HomeAssistant,
    running: MockConfigEntry,
    mock_api: AsyncMock,
    error: Exception,
    state: ConfigEntryState,
    reauth: bool,
) -> None:
    """The old integration keeps running until the new entry works, then the homes move."""
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)
    answer = mock_api.side_effect
    mock_api.side_effect = error

    new = await _take_over(hass)

    assert new.state is state
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH] * reauth
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert running.state is ConfigEntryState.LOADED

    mock_api.side_effect = answer
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert before.keys() <= _registry(hass, new.entry_id).keys()


async def test_what_changes_in_the_meantime_comes_along(
    hass: HomeAssistant, running: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """As long as the old integration is in use, its settings and views count."""
    answer = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientAuthenticationError("no")
    new = await _take_over(hass)
    hass.config_entries.async_update_entry(running, options=old_options(price_rating_threshold_low=-42))
    hass.config_entries.async_remove_subentry(running, VIEW_ID)
    added = MockConfigEntry(subentries_data=[old_view("01JOLDVIEW2", days=-14)]).subentries["01JOLDVIEW2"]
    hass.config_entries.async_add_subentry(running, added)
    await hass.config_entries.async_reload(OLD_ENTRY_ID)
    before = _registry(hass, OLD_ENTRY_ID)

    mock_api.side_effect = answer
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert new.subentries.keys() == {OLD_ENTRY_ID, "01JOLDVIEW2"}
    assert new.subentries[OLD_ENTRY_ID].data["options"]["price_rating_threshold_low"] == -42
    assert before.keys() <= _registry(hass, new.entry_id).keys()


async def test_a_change_during_the_setup_starts_it_over(hass: HomeAssistant, running: MockConfigEntry) -> None:
    """The homes were set up with the settings from before."""
    original = integration._async_first_refresh  # noqa: SLF001 - The seam between reading the settings and moving
    changes = [old_options(price_rating_threshold_low=-42)]

    async def refresh(homes: list[Any]) -> None:
        await original(homes)
        while changes:
            hass.config_entries.async_update_entry(running, options=changes.pop())

    before = _registry(hass, OLD_ENTRY_ID)
    with patch.object(integration, "_async_first_refresh", refresh):
        new = _new_entry(hass)
        await hass.config_entries.async_setup(new.entry_id)
        await hass.async_block_till_done()
        await hass.config_entries.async_reload(new.entry_id)
        await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert new.runtime_data.homes[OLD_ENTRY_ID].coordinator.home_config.options["price_rating_threshold_low"] == -42
    assert before.keys() <= _registry(hass, new.entry_id).keys()


async def test_an_old_entry_deleted_in_the_meantime_leaves_a_new_home(
    hass: HomeAssistant, running: MockConfigEntry, mock_api: AsyncMock
) -> None:
    answer = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientAuthenticationError("no")
    new = await _take_over(hass)
    await hass.config_entries.async_remove(OLD_ENTRY_ID)

    mock_api.side_effect = answer
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert _phases(new) is None


async def test_a_home_removed_here_in_the_meantime_stays_with_the_old_integration(
    hass: HomeAssistant, running: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """Nothing took it over, so its old entry must not be disabled."""
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)
    answer = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientAuthenticationError("no")
    new = await _take_over(hass)
    hass.config_entries.async_remove_subentry(new, OLD_ENTRY_ID)

    mock_api.side_effect = answer
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert _phases(new) is None
    assert running.state is ConfigEntryState.LOADED
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before


async def test_the_old_integration_may_be_gone_from_disk(hass: HomeAssistant, mock_api: AsyncMock) -> None:
    """Its entry cannot be set up, but what is registered moves all the same."""
    old = old_entry()
    old.add_to_hass(hass)
    _put_on_disk(hass, old, None, entities_moved=False, device_moved=False)
    assert not await hass.config_entries.async_setup(OLD_ENTRY_ID)

    new = await _take_over(hass)

    assert new.state is ConfigEntryState.LOADED
    assert old.disabled_by is ConfigEntryDisabler.USER
    assert er.async_get(hass).async_get(MY_PRICE).config_entry_id == new.entry_id
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown")


async def test_a_failure_without_the_old_integration_gives_back_what_is_registered(
    hass: HomeAssistant, mock_api: AsyncMock
) -> None:
    old = old_entry()
    old.add_to_hass(hass)
    _put_on_disk(hass, old, None, entities_moved=False, device_moved=False)
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    with _failing_disable():
        new = await _take_over(hass)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert old.disabled_by is None


@pytest.mark.usefixtures("installed", "mock_api")
async def test_two_accounts_move_on_their_own(hass: HomeAssistant, tibber_viewer: dict[str, Any]) -> None:
    await _start_old(hass, old_entry("a1"))
    other = await _start_old(hass, old_entry("b1", home_id="home-9", user_id="user-9"))
    first, second = _registry(hass, "a1"), _registry(hass, "b1", with_owner=True)

    new = await _take_over(hass)

    assert first.keys() <= _registry(hass, new.entry_id).keys()
    assert _registry(hass, "b1", with_owner=True) == second
    assert other.state is ConfigEntryState.LOADED

    tibber_viewer |= {"userId": "user-9", "homes": [{**tibber_viewer["homes"][0], "id": "home-9"}]}
    new_other = await _take_over(hass, "user-9")

    assert second.keys() <= _registry(hass, new_other.entry_id).keys()
    assert first.keys() <= _registry(hass, new.entry_id).keys()


@pytest.fixture
def two_homes(tibber_viewer: dict[str, Any]) -> None:
    """Have a second home in the account."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})


@pytest.mark.usefixtures("installed", "mock_api", "two_homes")
async def test_all_homes_of_an_account_move_together(hass: HomeAssistant) -> None:
    await _start_old(hass, old_entry("a1"))
    await _start_old(hass, old_entry("a2", home_id="home-2"))
    before = _registry(hass, "a1", "a2")

    new = await _take_over(hass)

    after = _registry(hass, new.entry_id)
    assert {key: after[key] for key in before} == before
    assert new.subentries.keys() == {"a1", "a2"}


@pytest.mark.usefixtures("installed", "mock_api", "two_homes")
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param(partial(_failing_entity, 5, "a"), id="second-homes-entity"),
        pytest.param(partial(_failing_device, 2, "a"), id="second-homes-device"),
        pytest.param(_failing_disable, id="disabling"),
    ],
)
async def test_one_home_that_fails_keeps_the_other_back(
    hass: HomeAssistant, failure: Callable[[], AbstractContextManager[Any]]
) -> None:
    olds = [await _start_old(hass, old_entry("a1")), await _start_old(hass, old_entry("a2", home_id="home-2"))]
    before = _registry(hass, "a1", "a2", with_owner=True)

    with failure():
        await _take_over(hass)

    assert _registry(hass, "a1", "a2", with_owner=True) == before
    assert [(old.state, old.disabled_by) for old in olds] == [(ConfigEntryState.LOADED, None)] * 2


@pytest.mark.usefixtures("installed", "mock_api", "two_homes")
async def test_what_is_saved_never_shows_half_of_it(hass: HomeAssistant) -> None:
    """Whenever the config entries are saved, either all old entries are in charge or none is."""
    olds = [await _start_old(hass, old_entry("a1")), await _start_old(hass, old_entry("a2", home_id="home-2"))]
    waiting, release = asyncio.Event(), asyncio.Event()
    seen: list[Any] = []
    original = ConfigEntries.async_reload

    async def reload(entries: ConfigEntries, entry_id: str) -> bool:
        waiting.set()
        await release.wait()
        return await original(entries, entry_id)

    @callback
    def look(_hass: HomeAssistant, _entry: ConfigEntry) -> None:
        # Home Assistant collects what it saves in a later turn, as this does
        hass.loop.call_soon(lambda: seen.append((*(old.disabled_by for old in olds), *_phases(new).values())))

    with patch.object(ConfigEntries, "async_reload", reload):
        new = _new_entry(hass)
        look(hass, new)
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, look)
        task = hass.async_create_task(hass.config_entries.async_setup(new.entry_id))
        await waiting.wait()
        await hass.async_add_executor_job(lambda: None)
        release.set()
        assert await task
    await hass.async_block_till_done()

    assert set(seen) == {
        (None, None, "pending", "pending"),
        (ConfigEntryDisabler.USER, ConfigEntryDisabler.USER, "moved", "moved"),
    }


def _account_with_a_home(hass: HomeAssistant) -> MockConfigEntry:
    """Add the entry of the account here, with the other home."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Tibber",
        unique_id=f"tibber_{TEST_USER_ID}",
        data={"provider": "tibber", "access_token": TEST_TOKEN, "account_id": TEST_USER_ID, "account_name": ""},
        subentries_data=[home_subentry(subentry_id="cabin", home_id="home-2", title="Cabin")],
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.usefixtures("two_homes")
async def test_an_account_that_is_here_gets_the_homes(hass: HomeAssistant, running: MockConfigEntry) -> None:
    account = _account_with_a_home(hass)
    assert await hass.config_entries.async_setup(account.entry_id)
    await hass.async_block_till_done()
    cabin = _registry(hass, account.entry_id)
    before = _registry(hass, OLD_ENTRY_ID)

    await async_take_over_into(hass, account, find_old_accounts(hass)[0])
    await hass.async_block_till_done()

    assert account.state is ConfigEntryState.LOADED
    after = _registry(hass, account.entry_id)
    assert {key: after[key] for key in before} == before
    assert {key: after[key] for key in cabin} == cabin


@pytest.mark.usefixtures("two_homes")
@pytest.mark.parametrize("failure", [None, _failing_disable], ids=["moves", "goes-back"])
async def test_a_battery_in_the_account_is_left_alone(
    hass: HomeAssistant, running: MockConfigEntry, failure: Callable[[], AbstractContextManager[Any]] | None
) -> None:
    account = _account_with_a_home(hass)
    hass.states.async_set("sensor.battery_charge", "50", {"unit_of_measurement": "%"})
    data = {
        CONF_HOME_ID: "home-2",
        "soc_entity": "sensor.battery_charge",
        "capacity_kwh": 2,
        "charge_power_w": 800,
        "discharge_power_w": 800,
        "grid_charging": False,
        "feed_in": False,
    }
    battery = ConfigSubentry(
        data=MappingProxyType(data), subentry_type=SUBENTRY_TYPE_BATTERY, title="Battery", unique_id=None
    )
    hass.config_entries.async_add_subentry(account, battery)
    assert await hass.config_entries.async_setup(account.entry_id)
    await hass.async_block_till_done()

    with failure() if failure else nullcontext():
        await async_take_over_into(hass, account, find_old_accounts(hass)[0])
        await hass.async_block_till_done()
    await hass.config_entries.async_reload(account.entry_id)
    await hass.async_block_till_done()

    assert account.state is ConfigEntryState.LOADED
    assert battery.subentry_id in account.subentries
    assert battery.subentry_id in account.runtime_data.batteries
    assert hass.states.get("sensor.battery_recommendation")


@pytest.mark.usefixtures("two_homes")
@pytest.mark.parametrize("failure", FAILURES)
async def test_a_failure_leaves_the_other_homes_of_the_account_running(
    hass: HomeAssistant, running: MockConfigEntry, failure: Callable[[], AbstractContextManager[Any]]
) -> None:
    account = _account_with_a_home(hass)
    assert await hass.config_entries.async_setup(account.entry_id)
    await hass.async_block_till_done()
    cabin = _registry(hass, account.entry_id)
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    with failure():
        await async_take_over_into(hass, account, find_old_accounts(hass)[0])
    await hass.config_entries.async_reload(account.entry_id)
    await hass.async_block_till_done()

    assert account.state is ConfigEntryState.LOADED
    assert list(account.subentries) == ["cabin"]
    assert _phases(account) is None
    assert _registry(hass, account.entry_id) == cabin
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert running.state is ConfigEntryState.LOADED


async def test_the_old_entry_enabled_again_later_takes_nothing_back(
    hass: HomeAssistant, running: MockConfigEntry
) -> None:
    """It creates its entities anew under other IDs; those here stay as they are, also after a restart."""
    _customise(hass)
    await hass.async_block_till_done()
    new = await _take_over(hass)
    taken_over = _registry(hass, new.entry_id, with_owner=True)

    await hass.config_entries.async_set_disabled_by(OLD_ENTRY_ID, None)
    await hass.async_block_till_done()
    again = _registry(hass, OLD_ENTRY_ID, with_owner=True)
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert running.state is ConfigEntryState.LOADED
    assert again
    assert not again.keys() & taken_over.keys()
    assert _registry(hass, new.entry_id, with_owner=True) == taken_over
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == again

    # And disabled once more, by a user who tidies up
    await hass.config_entries.async_set_disabled_by(OLD_ENTRY_ID, ConfigEntryDisabler.USER)
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert _registry(hass, new.entry_id, with_owner=True) == taken_over
    resume_takeovers(hass)
    assert _phases(new) is None


def _put_on_disk(
    hass: HomeAssistant,
    old: MockConfigEntry,
    new: MockConfigEntry | None,
    *,
    entities_moved: bool,
    device_moved: bool,
) -> tuple[str, str]:
    """Register the home the way the registries may have been saved, and return the IDs of its device and entity."""
    device_owner = new if device_moved and new else old
    entity_owner = new if entities_moved and new else old
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=device_owner.entry_id,
        config_subentry_id=None if device_owner is old else OLD_ENTRY_ID,
        identifiers={(OLD_DOMAIN, old.unique_id) if device_owner is old else (DOMAIN, PREFIX)},
        name="Home",
        sw_version="1.1.0",
    )
    dr.async_get(hass).async_update_device(device.id, name_by_user="My house")
    entity = er.async_get(hass).async_get_or_create(
        "sensor",
        OLD_DOMAIN if entity_owner is old else DOMAIN,
        f"{OLD_ENTRY_ID}_{SENSORS[0]}" if entity_owner is old else f"{PREFIX}_{SENSORS[0]}",
        config_entry=entity_owner,
        config_subentry_id=None if entity_owner is old else OLD_ENTRY_ID,
        device_id=device.id,
        translation_key=SENSORS[0],
    )
    er.async_get(hass).async_update_entity(entity.entity_id, new_entity_id=MY_PRICE)
    return device.id, entity.id


def _note_moved(hass: HomeAssistant, new: MockConfigEntry) -> None:
    note = {old_id: {**old, "phase": "moved"} for old_id, old in new.data["takeover"].items()}
    data = {**new.data, "takeover": note, "takeover_conclusion": True}
    hass.config_entries.async_update_entry(new, data=data)


@pytest.mark.usefixtures("installed", "mock_api")
@pytest.mark.parametrize("disabled", [False, True], ids=["enabled", "disabled"])
@pytest.mark.parametrize("device_moved", [False, True], ids=["device-old", "device-moved"])
@pytest.mark.parametrize("entities_moved", [False, True], ids=["entities-old", "entities-moved"])
async def test_an_old_entry_deleted_before_the_registries_were_saved_loses_nothing(
    hass: HomeAssistant,
    entities_moved: bool,
    device_moved: bool,
    disabled: bool,
) -> None:
    """The registries still name it, and Home Assistant clears away what belongs to no entry once it has started."""
    hass.set_state(CoreState.starting)
    old = old_entry()
    old.add_to_hass(hass)
    new = _new_entry(hass)
    device_id, entity_id = _put_on_disk(hass, old, new, entities_moved=entities_moved, device_moved=device_moved)
    _note_moved(hass, new)
    # As if only the config entries were saved: removing it would clear the registries
    del hass.config_entries._entries[OLD_ENTRY_ID]  # noqa: SLF001
    if disabled:
        object.__setattr__(new, "disabled_by", ConfigEntryDisabler.USER)
    dr.async_setup_cleanup(hass, dr.async_get(hass))

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    hass.bus.async_fire_internal(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()

    entity = er.async_get(hass).async_get(MY_PRICE)
    assert entity is not None
    assert (entity.id, entity.unique_id) == (entity_id, f"{PREFIX}_{SENSORS[0]}")
    assert (entity.config_entry_id, entity.config_subentry_id) == (new.entry_id, OLD_ENTRY_ID)
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, PREFIX), new.entry_id)
    assert (device.id, device.name_by_user, entity.device_id) == (device_id, "My house", device_id)
    # Its notice may have been lost as well
    notice = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_done_{new.entry_id}")
    assert bool(notice) == (not disabled)
    resume_takeovers(hass)
    assert _phases(new) is None


@pytest.mark.usefixtures("mock_api", "two_homes")
async def test_no_old_entry_starts_while_another_is_disabled(hass: HomeAssistant) -> None:
    """At a start the old integration may load only then, and would create the entities of a home a second time."""
    new_entries: list[MockConfigEntry] = []
    phases: list[Any] = []
    with old_integration(hass, on_setup=lambda _entry: phases.append(set(_phases(new_entries[0]).values()))):
        old_entry("a1").add_to_hass(hass)
        old_entry("a2", home_id="home-2").add_to_hass(hass)
        new_entries.append(_new_entry(hass))

        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()

    assert new_entries[0].state is ConfigEntryState.LOADED
    assert _phases(new_entries[0]) == {"a1": "moved", "a2": "moved"}
    assert {"moved"} not in phases


@pytest.mark.usefixtures("installed", "mock_api")
@pytest.mark.parametrize("old_first", [True, False], ids=["old-first", "new-first"])
@pytest.mark.parametrize("device_moved", [False, True], ids=["device-old", "device-moved"])
@pytest.mark.parametrize("entities_moved", [False, True], ids=["entities-old", "entities-moved"])
@pytest.mark.parametrize("phase", ["pending", "moved"])
async def test_a_restart_in_between_ends_in_the_same_place(
    hass: HomeAssistant,
    freezer: Any,
    phase: str,
    entities_moved: bool,
    device_moved: bool,
    old_first: bool,
) -> None:
    """Whichever of the three files is the older one, the home the user knows is here afterwards."""
    old = old_entry()
    old.add_to_hass(hass)
    new = _new_entry(hass)
    device_id, entity_id = _put_on_disk(hass, old, new, entities_moved=entities_moved, device_moved=device_moved)
    if phase == "moved":
        _note_moved(hass, new)
        object.__setattr__(old, "disabled_by", ConfigEntryDisabler.USER)
    freezer.tick(60)

    for domain in (OLD_DOMAIN, DOMAIN) if old_first else (DOMAIN, OLD_DOMAIN):
        assert await async_setup_component(hass, domain, {})
        await hass.async_block_till_done()

    assert new.state is ConfigEntryState.LOADED
    assert old.disabled_by is ConfigEntryDisabler.USER
    entity = er.async_get(hass).async_get(MY_PRICE)
    assert entity is not None
    assert (entity.id, entity.platform, entity.unique_id) == (entity_id, DOMAIN, f"{PREFIX}_{SENSORS[0]}")
    assert (entity.config_entry_id, entity.config_subentry_id) == (new.entry_id, OLD_ENTRY_ID)
    assert hass.states.get(MY_PRICE).state not in ("unavailable", "unknown", "1")
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, PREFIX), new.entry_id)
    assert (device.id, device.name_by_user, entity.device_id) == (device_id, "My house", device_id)

    # What the next start finds is what was saved
    resume_takeovers(hass)
    assert _phases(new) is None


@pytest.mark.usefixtures("mock_api")
async def test_something_younger_in_the_way_stops_the_takeover(hass: HomeAssistant, freezer: Any) -> None:
    """It can only be a copy of what the user knows, which must not end up beside it."""
    old = old_entry()
    old.add_to_hass(hass)
    new = _new_entry(hass)
    _put_on_disk(hass, old, None, entities_moved=False, device_moved=False)
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)
    freezer.tick(60)
    er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{PREFIX}_{SENSORS[0]}", suggested_object_id="copy")

    await hass.config_entries.async_setup(new.entry_id)
    await hass.async_block_till_done()

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before


async def _interrupt(hass: HomeAssistant, moment: str, *, account: MockConfigEntry | None) -> MockConfigEntry:
    """Start a takeover, cancel it at a moment, and return the entry of the account."""
    with paused(moment) as pause:
        if account is None:
            entry = _new_entry(hass)
            work = hass.config_entries.async_setup(entry.entry_id)
        else:
            entry = account
            work = async_take_over_into(hass, account, find_old_accounts(hass)[0])
        task = hass.async_create_task(work)
        await pause.reached.wait()
        task.cancel()
        pause.go_on.set()
        await asyncio.wait([task])
    await hass.async_block_till_done()
    return entry


@pytest.mark.usefixtures("two_homes")
@pytest.mark.parametrize("account_is_here", [False, True], ids=["new-account", "account-here"])
@pytest.mark.parametrize("moment", MOMENTS)
async def test_a_cancelled_takeover_gives_everything_back(
    hass: HomeAssistant,
    running: MockConfigEntry,
    moment: str,
    account_is_here: bool,
) -> None:
    """Nothing is left half done, and the old integration runs."""
    account = _account_with_a_home(hass) if account_is_here else None
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    entry = await _interrupt(hass, moment, account=account)

    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert running.disabled_by is None
    assert running.state is ConfigEntryState.LOADED
    assert "moved" not in (_phases(entry) or {}).values()


@pytest.mark.usefixtures("two_homes")
@pytest.mark.parametrize("account_is_here", [False, True], ids=["new-account", "account-here"])
@pytest.mark.parametrize("moment", MOMENTS)
async def test_a_shutdown_in_the_middle_is_finished_by_the_next_start(
    hass: HomeAssistant,
    running: MockConfigEntry,
    moment: str,
    account_is_here: bool,
) -> None:
    """Home Assistant cancels what is still running when it stops, and saves what it has."""
    account = _account_with_a_home(hass) if account_is_here else None
    before = _registry(hass, OLD_ENTRY_ID)

    hass.set_state(CoreState.stopping)
    entry = await _interrupt(hass, moment, account=account)

    assert before.keys() <= _registry(hass, OLD_ENTRY_ID, entry.entry_id).keys()

    # What a start does: everything is set up from what was saved
    for platform in ("sensor", "binary_sensor", "number", "switch"):
        await hass.config_entries.async_forward_entry_unload(entry, platform)
    hass.set_state(CoreState.running)
    resume_takeovers(hass)
    await hass.config_entries.async_reload(OLD_ENTRY_ID)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    after = _registry(hass, entry.entry_id)
    assert {key: after[key] for key in before} == before
    assert running.disabled_by is ConfigEntryDisabler.USER


def _broken_platform() -> AbstractContextManager[Any]:
    """Fail in the setup of a platform, which Home Assistant catches and logs."""
    return patch.object(sensor_platform, "ENTITY_DESCRIPTIONS", None)


def _broken_entity() -> AbstractContextManager[Any]:
    """Fail to add a single entity, which Home Assistant catches as well."""
    original = ElectricityPricesSensor.async_added_to_hass

    async def added(entity: ElectricityPricesSensor) -> None:
        if entity.entity_description.key == SENSORS[0]:
            raise ValueError(entity.entity_id)
        await original(entity)

    return patch.object(ElectricityPricesSensor, "async_added_to_hass", added)


@pytest.mark.parametrize("failure", [_broken_platform, _broken_entity])
async def test_entities_that_do_not_arrive_send_the_homes_back(
    hass: HomeAssistant, running: MockConfigEntry, failure: Callable[[], AbstractContextManager[Any]]
) -> None:
    """Home Assistant only logs it, and the setup would succeed without the entities."""
    before = _registry(hass, OLD_ENTRY_ID, with_owner=True)

    with failure():
        new = await _take_over(hass)

    assert new.state is ConfigEntryState.SETUP_ERROR
    assert _registry(hass, OLD_ENTRY_ID, with_owner=True) == before
    assert running.state is ConfigEntryState.LOADED

    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()
    assert new.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("installed", "mock_api")
async def test_the_list_after_a_restart_waits_for_automations_and_scripts(hass: HomeAssistant, tmp_path: Path) -> None:
    """They are set up later than this integration, and a list without them would say that nothing is to be changed."""
    hass.config.config_dir = str(tmp_path)
    hass.set_state(CoreState.starting)
    old = old_entry()
    old.add_to_hass(hass)
    new = _new_entry(hass)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    notice = f"takeover_done_{new.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, notice) is None

    script = {"plan": {"sequence": [{"action": "tibber_prices.get_price"}]}}
    assert await async_setup_component(hass, "script", {"script": script})
    hass.bus.async_fire_internal(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()

    assert (
        "tibber_prices.get_price"
        in ir.async_get(hass).async_get_issue(DOMAIN, notice).translation_placeholders["changes"]
    )


@pytest.mark.usefixtures("installed")
async def test_the_list_outlives_restarts_before_home_assistant_has_started(
    hass: HomeAssistant, mock_api: AsyncMock, tmp_path: Path
) -> None:
    """It is owed until a start finds it, also when the first setup after a restart fails."""
    hass.config.config_dir = str(tmp_path)
    hass.set_state(CoreState.starting)
    old = old_entry()
    old.add_to_hass(hass)
    new = _new_entry(hass)
    _put_on_disk(hass, old, new, entities_moved=True, device_moved=True)
    _note_moved(hass, new)
    object.__setattr__(old, "disabled_by", ConfigEntryDisabler.USER)
    answer = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientCommunicationError("no")
    notice = f"takeover_done_{new.entry_id}"

    # The first start finds the homes in their place, but the setup fails, and Home Assistant restarts once more
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert new.state is ConfigEntryState.SETUP_RETRY
    assert _phases(new) is None
    resume_takeovers(hass)
    mock_api.side_effect = answer
    await hass.config_entries.async_reload(new.entry_id)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, notice) is None

    # And again, before the notice was made
    resume_takeovers(hass)
    assert new.data["takeover_conclusion"]
    hass.bus.async_fire_internal(EVENT_HOMEASSISTANT_STARTED)
    hass.set_state(CoreState.running)
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, notice) is not None

    # A start that finds it knows that it was saved
    resume_takeovers(hass)
    assert "takeover_conclusion" not in new.data
