"""Moving a home to an account that is signed in to on the way, through the real flow."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import CONF_CREATED_FOR_MOVE, DOMAIN, SUBENTRY_TYPE_HOME
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID
from tests.test_octopus_germany import CREDENTIALS, GO, OctopusServer, agreement, failure, malo, place, server

from .test_replace_home import MALO, octopus
from .test_source_change import (
    _add_zone,
    _choose_place,
    _fail_moving_a_device,
    _finish,
    _registry,
    exchange,
    exchange_prices,
    stored_files,
)

__all__ = ["exchange", "exchange_prices", "octopus", "server", "stored_files"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


def _entries(hass: HomeAssistant) -> dict[str, ConfigEntry]:
    return {entry.unique_id: entry for entry in hass.config_entries.async_entries(DOMAIN) if entry.unique_id}


async def _configure(hass: HomeAssistant, result: Any, user_input: dict[str, Any]) -> dict[str, Any]:
    return dict(await hass.config_entries.subentries.async_configure(result["flow_id"], user_input))


@pytest.fixture
def two_places(server: OctopusServer) -> OctopusServer:
    """An Octopus account with a second place, so that the home has to be chosen."""
    server.accounts["A-1"] = [
        place(malo(agreement(GO)), malo(agreement(GO), number="10000000002"), address="Teststraße 1\n10115 Berlin")
    ]
    return server


async def _sign_in_to_octopus(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dict[str, Any]:
    page = await _choose_place(hass, entry, subentry_id, "new:octopus_germany")
    assert page["step_id"] == "octopus_germany"
    return await _configure(hass, page, CREDENTIALS)


async def test_a_home_moves_to_an_account_signed_in_to_on_the_way(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    two_places: OctopusServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    tibber = init_integration
    before = _registry(hass, tibber)

    page = await _sign_in_to_octopus(hass, tibber, TEST_HOME_SUBENTRY_ID)

    assert page["step_id"] == "change_source_home"
    assert "octopus_germany_4711" not in _entries(hass), "nothing is stored before the move is confirmed"

    page = await _configure(hass, page, {"source_home": MALO})
    assert page["step_id"] == "change_source_confirm"
    assert "octopus_germany_4711" not in _entries(hass)
    result = await _finish(hass, await _configure(hass, page, {}))

    assert result["reason"] == "source_changed"
    created = _entries(hass)["octopus_germany_4711"]
    assert created.title == "Octopus Energy Germany (user@example.com)"
    assert CONF_CREATED_FOR_MOVE not in created.data
    assert created.data["password"] == CREDENTIALS["password"]
    assert list(created.subentries) == [TEST_HOME_SUBENTRY_ID]
    assert created.state is ConfigEntryState.LOADED
    assert not tibber.subentries, "the old account stays without a home"
    assert tibber.entry_id in {entry.entry_id for entry in _entries(hass).values()}
    assert {value[0] for value in _registry(hass, created).values()} >= {value[0] for value in before.values()}
    assert CREDENTIALS["password"] not in caplog.text


async def test_with_one_home_there_is_nothing_to_choose(
    hass: HomeAssistant, init_integration: MockConfigEntry, server: OctopusServer
) -> None:
    page = await _sign_in_to_octopus(hass, init_integration, TEST_HOME_SUBENTRY_ID)

    assert page["step_id"] == "change_source_confirm"


async def test_wrong_credentials_keep_the_form_open(
    hass: HomeAssistant, init_integration: MockConfigEntry, server: OctopusServer
) -> None:
    server.login_errors = [failure("KT-CT-1134")]

    page = await _sign_in_to_octopus(hass, init_integration, TEST_HOME_SUBENTRY_ID)

    assert page["step_id"] == "octopus_germany"
    assert page["errors"] == {"base": "auth"}
    assert set(_entries(hass)) == {init_integration.unique_id}


async def test_the_account_the_home_is_in_is_refused(
    hass: HomeAssistant, init_integration: MockConfigEntry, mock_api: AsyncMock
) -> None:
    page = await _choose_place(hass, init_integration, TEST_HOME_SUBENTRY_ID, "new:tibber")

    result = await _configure(hass, page, {"access_token": "token"})

    assert result["errors"] == {"base": "same_account"}


async def test_an_account_that_is_set_up_already_is_gone_on_with(
    hass: HomeAssistant, init_integration: MockConfigEntry, exchange: ConfigEntry, mock_api: AsyncMock
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    page = await _choose_place(hass, exchange, zone, "new:tibber")

    result = await _configure(hass, page, {"access_token": "another-token"})

    # The one home of the account is set up, so the confirmation says it is replaced
    assert result["step_id"] == "change_source_confirm"
    assert "will be removed" in result["description_placeholders"]["changes"]
    assert init_integration.data["access_token"] != "another-token"
    assert len(_entries(hass)) == 2


async def test_a_home_moves_between_two_accounts_of_one_source(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    tibber = init_integration
    tibber_viewer["userId"] = "user-2"
    tibber_viewer["homes"][0]["id"] = "home-of-user-2"

    page = await _choose_place(hass, tibber, TEST_HOME_SUBENTRY_ID, "new:tibber")
    page = await _configure(hass, page, {"access_token": "token-2"})
    assert page["step_id"] == "change_source_confirm"
    result = await _finish(hass, await _configure(hass, page, {}))

    assert result["reason"] == "source_changed"
    assert list(_entries(hass)["tibber_user-2"].subentries) == [TEST_HOME_SUBENTRY_ID]
    assert not tibber.subentries


@pytest.mark.parametrize("steps", [0, 1, 2], ids=["login", "homes", "confirmation"])
async def test_closing_the_dialog_leaves_nothing(
    hass: HomeAssistant, init_integration: MockConfigEntry, two_places: OctopusServer, steps: int
) -> None:
    before = _registry(hass, init_integration)
    page = await _choose_place(hass, init_integration, TEST_HOME_SUBENTRY_ID, "new:octopus_germany")
    for user_input in (CREDENTIALS, {"source_home": MALO})[:steps]:
        page = await _configure(hass, page, user_input)

    hass.config_entries.subentries.async_abort(page["flow_id"])
    await hass.async_block_till_done()

    assert set(_entries(hass)) == {init_integration.unique_id}
    assert _registry(hass, init_integration) == before


async def test_closing_at_the_question_about_fees_leaves_nothing(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    before = _registry(hass, init_integration)
    page = await _choose_zone_and_service(hass, init_integration, TEST_HOME_SUBENTRY_ID)
    result = await _configure(hass, page, {})
    assert result["step_id"] == "fees"

    hass.config_entries.subentries.async_abort(result["flow_id"])
    await hass.async_block_till_done()

    assert set(_entries(hass)) == {init_integration.unique_id}
    assert _registry(hass, init_integration) == before


async def test_closing_while_the_home_moves_does_not_stop_the_move(
    hass: HomeAssistant, init_integration: MockConfigEntry, server: OctopusServer
) -> None:
    page = await _sign_in_to_octopus(hass, init_integration, TEST_HOME_SUBENTRY_ID)
    result = await _configure(hass, page, {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS

    hass.config_entries.subentries.async_abort(result["flow_id"])
    await hass.async_block_till_done()

    assert list(_entries(hass)["octopus_germany_4711"].subentries) == [TEST_HOME_SUBENTRY_ID]


@pytest.mark.parametrize("closed", [False, True], ids=["waiting", "closed"])
async def test_a_move_that_fails_takes_the_new_account_away_again(
    hass: HomeAssistant, init_integration: MockConfigEntry, server: OctopusServer, closed: bool
) -> None:
    before = _registry(hass, init_integration)
    page = await _sign_in_to_octopus(hass, init_integration, TEST_HOME_SUBENTRY_ID)

    with _fail_moving_a_device(1):
        result = await _configure(hass, page, {})
        if closed:
            hass.config_entries.subentries.async_abort(result["flow_id"])
            await hass.async_block_till_done()
        else:
            result = await _finish(hass, result)
            assert result["reason"] == "source_change_failed"

    assert set(_entries(hass)) == {init_integration.unique_id}
    assert _registry(hass, init_integration) == before
    assert init_integration.state is ConfigEntryState.LOADED
    notice = ir.async_get(hass).async_get_issue(DOMAIN, f"source_change_{TEST_HOME_SUBENTRY_ID}")
    assert (notice is not None) is closed


async def _choose_zone_and_service(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dict[str, Any]:
    """Go to the confirmation of a move to exchange prices that have no entry."""
    page = await _choose_place(hass, entry, subentry_id, "new:exchange")
    assert page["step_id"] == "change_source_zone"
    page = await _configure(hass, page, {"home_id": "DE-LU"})
    assert page["step_id"] == "exchange"
    page = await _configure(hass, page, {"service_1": "smard"})
    assert page["step_id"] == "change_source_confirm"
    return page


async def test_a_home_moves_to_exchange_prices_without_an_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    page = await _choose_zone_and_service(hass, init_integration, TEST_HOME_SUBENTRY_ID)
    assert "exchange_public" not in _entries(hass)

    result = await _finish(hass, await _configure(hass, page, {}))

    assert result["reason"] == "source_changed"
    created = _entries(hass)["exchange_public"]
    assert created.data["services"] == ["smard"]
    assert list(created.subentries) == [TEST_HOME_SUBENTRY_ID]


async def test_a_home_moves_from_exchange_prices_to_an_account_that_is_new(
    hass: HomeAssistant, exchange: ConfigEntry, init_integration: MockConfigEntry
) -> None:
    zone = await _add_zone(hass, exchange, "DE-LU")
    await hass.config_entries.async_remove(init_integration.entry_id)
    await hass.async_block_till_done()

    page = await _choose_place(hass, exchange, zone, "new:tibber")
    page = await _configure(hass, page, {"access_token": "token"})
    result = await _finish(hass, await _configure(hass, page, {}))

    assert result["reason"] == "source_changed"
    [created] = [entry for entry in _entries(hass).values() if entry is not exchange]
    assert list(created.subentries) == [zone]
    assert created.subentries[zone].data["home_id"] == TEST_HOME_ID


@pytest.mark.parametrize("arrived", [False, True], ids=["no-home", "home"])
async def test_a_restart_settles_the_entry_that_was_created_for_a_move(
    hass: HomeAssistant, mock_api: AsyncMock, config_entry: MockConfigEntry, arrived: bool
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=config_entry.unique_id,
        data={**config_entry.data, CONF_CREATED_FOR_MOVE: True},
        subentries_data=list(config_entry.as_dict()["subentries"]) if arrived else [],
    )
    entry.add_to_hass(hass)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    kept = hass.config_entries.async_get_entry(entry.entry_id)
    assert (kept is not None) is arrived
    homes = [each for each in (kept.subentries.values() if kept else ()) if each.subentry_type == SUBENTRY_TYPE_HOME]
    assert bool(homes) is arrived
    assert CONF_CREATED_FOR_MOVE not in (kept.data if kept else {})
