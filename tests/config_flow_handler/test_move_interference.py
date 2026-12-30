"""What happens beside a move of a home must not cost a home, a view or a history."""

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import ElectricityPricesApiClientAuthenticationError
from custom_components.electricity_prices.api.tibber.client import ElectricityPricesTibberClient
from custom_components.electricity_prices.config_flow_handler import source_change
from custom_components.electricity_prices.const import CONF_REPLACING, CONF_TAKEOVER, DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.utils.takeover import find_old_accounts
from custom_components.electricity_prices.utils.takeover.resume import settle_replaced_takeover
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.translation import async_get_translations
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, TEST_TOKEN

from .test_several_homes_per_zone import _add_view as _add_view_of
from .test_source_change import (
    _add_zone,
    _choose_place,
    _confirm_page,
    _finish,
    _registry,
    exchange,
    exchange_prices,
    stored_files,
)

__all__ = ["exchange", "exchange_prices", "stored_files"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


async def _configure(hass: HomeAssistant, page: Any, user_input: dict[str, Any]) -> dict[str, Any]:
    return dict(await hass.config_entries.subentries.async_configure(page["flow_id"], user_input))


def _after_setup(act: Any) -> Any:
    """Do something once the new source has set up the home, while the move is still running."""
    original = source_change._async_set_up_target  # noqa: SLF001 - The seam between the setup and the removals

    async def set_up(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> None:
        await original(hass, entry, subentry_id)
        await act()

    return patch.object(source_change, "_async_set_up_target", set_up)


def _after_unload(hass: HomeAssistant, entry_id: str, act: Any) -> Any:
    """Do something as soon as an entry is unloaded for the move."""
    original = hass.config_entries.async_unload
    done: list[bool] = []

    async def unload(unloading: str) -> bool:
        result = await original(unloading)
        if unloading == entry_id and not done:
            done.append(True)
            await act()
        return result

    return patch.object(hass.config_entries, "async_unload", unload)


async def test_nothing_else_moves_while_a_home_moves(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """Neither the home that moves, nor the one it replaces, nor another one into or out of these accounts."""
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    pages = [
        await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID),
        await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID),
        await _confirm_page(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "FR"),
    ]
    go_on = asyncio.Event()

    with _after_setup(go_on.wait):
        running = await _configure(hass, pages[0], {"confirm_replace": True})
        assert running["type"] is FlowResultType.SHOW_PROGRESS
        try:
            for _ in range(20):
                await asyncio.sleep(0)
            for page, data in ((pages[1], {"confirm_replace": True}), (pages[2], {})):
                refused = await _configure(hass, page, data)
                assert refused.get("reason") == "source_change_running"
        finally:
            # Else the teardown would wait for the move for good
            go_on.set()
        result = await _finish(hass, running)

    assert result["reason"] == "source_changed"
    assert list(tibber.subentries) == [zone]


async def test_what_cannot_be_given_back_keeps_its_home(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """A subentry is never removed with registry entries on it that could not be moved back."""
    tibber = init_integration
    entities = er.async_entries_for_config_entry(er.async_get(hass), tibber.entry_id)
    kept = {entity.id for entity in entities}
    page = await _confirm_page(hass, tibber, TEST_HOME_SUBENTRY_ID, exchange, "DE-LU")
    original = er.EntityRegistry.async_update_entity

    def update(registry: er.EntityRegistry, entity_id: str, **changes: Any) -> Any:
        if changes.get("config_entry_id") == tibber.entry_id:
            raise ValueError(entity_id)
        return original(registry, entity_id, **changes)

    async def fail() -> None:
        raise ValueError

    with _after_setup(fail), patch.object(er.EntityRegistry, "async_update_entity", update):
        result = await _finish(hass, await _configure(hass, page, {}))

    assert result["reason"] == "source_change_stopped"
    assert kept <= set(_registry(hass, tibber, exchange))
    assert TEST_HOME_SUBENTRY_ID in exchange.subentries


@pytest.mark.parametrize("home", ["replaced", "moving"])
async def test_a_view_added_while_the_home_moves_is_kept(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, home: str
) -> None:
    """What the user did not confirm is not removed."""
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)
    entry = tibber if home == "replaced" else exchange
    before = set(entry.subentries)
    added: list[str] = []

    async def add() -> None:
        flows = hass.config_entries.subentries
        result = await flows.async_init((entry.entry_id, "time_travel"), context={"source": "user"})
        result = await flows.async_configure(result["flow_id"], {"virtual_time_offset_mode": "days"})
        await flows.async_configure(result["flow_id"], {"virtual_time_offset_days": -7})
        added.extend(set(entry.subentries) - before)

    seam = _after_unload(hass, tibber.entry_id, add) if home == "replaced" else _after_setup(add)
    with seam:
        result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_change_stopped"
    assert added[0] in entry.subentries
    assert TEST_HOME_SUBENTRY_ID in tibber.subentries
    assert zone in exchange.subentries
    assert tibber.state is ConfigEntryState.LOADED


async def test_a_replaced_home_removed_while_the_other_moves_needs_no_removal(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """The move comes to its end."""
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)

    async def remove() -> None:
        hass.config_entries.async_remove_subentry(tibber, TEST_HOME_SUBENTRY_ID)

    with _after_setup(remove):
        result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_changed"
    assert list(tibber.subentries) == [zone]
    assert exchange.state is ConfigEntryState.LOADED
    assert tibber.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("fails", [False, True], ids=["setup-works", "setup-fails"])
async def test_removing_the_home_that_moves_stops_the_move(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, fails: bool
) -> None:
    """The home at the target keeps everything, and nothing of the removed one stays."""
    zone = await _add_zone(hass, exchange, "DE-LU")
    other = await _add_zone(hass, exchange, "FR")
    await _add_view_of(hass, exchange, "DE-LU")
    tibber = init_integration
    kept = _registry(hass, tibber)
    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)

    async def remove() -> None:
        hass.config_entries.async_remove_subentry(exchange, zone)
        if fails:
            raise ValueError

    with _after_setup(remove):
        result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_home_removed"
    assert list(tibber.subentries) == [TEST_HOME_SUBENTRY_ID]
    assert list(exchange.subentries) == [other]
    assert _registry(hass, tibber) == kept
    for entry in (tibber, exchange):
        assert not [value for value in _registry(hass, entry).values() if value[7] not in entry.subentries]
        assert entry.state is ConfigEntryState.LOADED


async def test_removing_the_old_account_while_the_home_moves_does_not_stop_the_replacement(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)
    done = asyncio.Event()

    async def remove() -> None:
        await hass.config_entries.async_remove(exchange.entry_id)
        done.set()

    with _after_setup(remove):
        running = await _configure(hass, page, {"confirm_replace": True})
        await done.wait()
        await hass.async_block_till_done()

    assert running["type"] is FlowResultType.SHOW_PROGRESS
    assert list(tibber.subentries) == [zone]
    assert CONF_REPLACING not in tibber.subentries[zone].data
    assert tibber.state is ConfigEntryState.LOADED


async def test_a_home_removed_before_it_moved_is_not_brought_back(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    other = await _add_zone(hass, exchange, "FR")
    page = await _confirm_page(hass, exchange, zone, init_integration, TEST_HOME_ID)

    async def remove() -> None:
        hass.config_entries.async_remove_subentry(exchange, zone)

    with _after_unload(hass, exchange.entry_id, remove):
        result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_home_removed"
    assert list(exchange.subentries) == [other]
    assert list(init_integration.subentries) == [TEST_HOME_SUBENTRY_ID]
    assert exchange.state is ConfigEntryState.LOADED


def _refuse(token: str, mock_api: AsyncMock) -> None:
    """Let Tibber refuse one access token."""
    answer = mock_api.side_effect

    async def refusing(client: ElectricityPricesTibberClient, *args: Any, **kwargs: Any) -> Any:
        if client._access_token == token:  # noqa: SLF001 - Which token a request is made with
            raise ElectricityPricesApiClientAuthenticationError("refused")
        return await answer(client, *args, **kwargs)

    mock_api.side_effect = refusing


@pytest.mark.parametrize("refused", [True, False], ids=["stored-refused", "stored-works"])
async def test_a_new_token_replaces_a_stored_one_that_is_refused(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    mock_api: AsyncMock,
    refused: bool,
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    if refused:
        _refuse(TEST_TOKEN, mock_api)
        # As the coordinator does when Tibber refuses the token
        tibber.async_start_reauth(hass)
        await hass.async_block_till_done()
        assert list(tibber.async_get_active_flows(hass, {SOURCE_REAUTH}))

    page = await _choose_place(hass, exchange, zone, "new:tibber")
    page = await _configure(hass, page, {"access_token": "token-2"})
    assert tibber.data["access_token"] == TEST_TOKEN, "nothing is stored before the move is confirmed"
    result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_changed"
    assert tibber.data["access_token"] == ("token-2" if refused else TEST_TOKEN)
    assert tibber.state is ConfigEntryState.LOADED
    assert not list(tibber.async_get_active_flows(hass, {SOURCE_REAUTH}))


async def test_replacing_a_home_of_tibber_prices_keeps_that_it_was_taken_over(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry
) -> None:
    """The old entry is not offered again, and the notice that offers to delete it still comes."""
    zone = await _add_zone(hass, exchange, "DE-LU")
    tibber = init_integration
    old = MockConfigEntry(
        domain="tibber_prices",
        entry_id=TEST_HOME_SUBENTRY_ID,
        title="Old home",
        data={"home_id": TEST_HOME_ID, "access_token": "old", "user_id": "user-1"},
        version=1,
        minor_version=3,
        disabled_by=ConfigEntryDisabler.USER,
    )
    old.add_to_hass(hass)
    note = {old.entry_id: {"phase": "moved", "unique_id": f"{tibber.unique_id}_{TEST_HOME_ID}"}}
    hass.config_entries.async_update_entry(tibber, data={**tibber.data, CONF_TAKEOVER: note})
    assert not find_old_accounts(hass)

    page = await _confirm_page(hass, exchange, zone, tibber, TEST_HOME_ID)
    result = await _finish(hass, await _configure(hass, page, {"confirm_replace": True}))

    assert result["reason"] == "source_changed"
    assert not find_old_accounts(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_old_entries_{tibber.entry_id}")
    assert CONF_TAKEOVER not in tibber.data
    # Also after the home has moved on
    page = await _confirm_page(hass, tibber, zone, exchange, "DE-LU")
    await _finish(hass, await _configure(hass, page, {}))
    assert not find_old_accounts(hass)


@pytest.mark.parametrize("state", ["unloaded", "unloaded-exchange"])
async def test_an_account_that_is_not_loaded_is_named_with_the_reason(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, state: str
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    entry, home_entry, home = (
        (exchange, init_integration, TEST_HOME_SUBENTRY_ID)
        if state == "unloaded-exchange"
        else (init_integration, exchange, zone)
    )
    await hass.config_entries.async_unload(entry.entry_id)
    flows = hass.config_entries.subentries
    result = await flows.async_init(
        (home_entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": "reconfigure", "subentry_id": home}
    )

    result = await _configure(hass, result, {"next_step_id": "change_source"})

    assert f"{entry.title}: could not be asked (not available right now" in result["description_placeholders"]["note"]


@pytest.mark.parametrize("error", ["auth", "rate_limited", "connection", "service_error", "unknown"])
async def test_every_error_of_an_account_has_a_text(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    exchange: ConfigEntry,
    error: str,
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    init_integration.runtime_data.asked_account_at = None
    init_integration.runtime_data.asked_account = None
    for home in init_integration.runtime_data.homes.values():
        home.coordinator._price_data_manager._account = None  # noqa: SLF001 - As before the account was ever read.

    with patch.object(source_change, "async_check_credentials", AsyncMock(return_value=(None, error))):
        result = await _choose_place(hass, exchange, zone, f"entry:{init_integration.entry_id}")

    translations = await async_get_translations(hass, "en", "config_subentries", {DOMAIN})
    assert f"component.{DOMAIN}.config_subentries.home.error.{result['errors']['base']}" in translations


@pytest.mark.parametrize("language", ["de", "en", "nb", "nl", "sv"])
def test_every_way_out_of_the_change_has_a_text(language: str) -> None:
    path = Path(__file__).parent.parent.parent / f"custom_components/electricity_prices/translations/{language}.json"
    texts = json.loads(path.read_text(encoding="utf-8"))["config_subentries"]["home"]
    account = ["auth", "rate_limited", "connection", "service_error", "unknown"]
    errors = [*account, *(f"new_{each}" for each in account), "no_prices", "no_active_subscription"]
    errors += ["subscription_expired", "same_account", "not_confirmed", "duplicate_service", "zone_not_covered"]
    errors += ["confirm_replace_required", "source_replaced_changed"]
    aborts = [*account, "no_homes", "source_changed", "source_change_failed", "source_change_stopped"]
    aborts += ["source_change_running", "source_change_not_now", "source_change_interrupted", "source_home_taken"]
    aborts += ["source_replaced_changed", "source_account_added", "source_gone", "source_home_removed"]

    assert not set(errors) - texts["error"].keys()
    assert not set(aborts) - texts["abort"].keys()


async def test_the_offers_to_delete_old_entries_add_up(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    tibber = init_integration
    note = {}
    for old_id in ("old-1", "old-2"):
        MockConfigEntry(domain="tibber_prices", entry_id=old_id, title=old_id, data={}).add_to_hass(hass)
        note[old_id] = {"phase": "moved", "unique_id": old_id}
    hass.config_entries.async_update_entry(tibber, data={**tibber.data, CONF_TAKEOVER: note})

    settle_replaced_takeover(hass, tibber, ["old-1"])
    settle_replaced_takeover(hass, tibber, ["old-2"])

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_old_entries_{tibber.entry_id}")
    assert issue
    assert issue.data == {"old_entries": "old-1,old-2"}
    assert issue.translation_placeholders == {"homes": "old-1, old-2"}
