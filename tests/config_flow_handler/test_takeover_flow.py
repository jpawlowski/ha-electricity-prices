"""Taking over a setup of tibber_prices through the steps of the setup, and the notices it leaves."""

from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

import custom_components.electricity_prices as integration
from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
)
from custom_components.electricity_prices.config_flow_handler import takeover_flow
from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.utils.blueprints import async_load_selection
from custom_components.electricity_prices.utils.takeover import ElectricityPricesTakeover, move, resume_takeovers
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntries,
    ConfigEntry,
    ConfigEntryDisabler,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_TOKEN, TEST_USER_ID, home_subentry
from tests.takeover.common import MOMENTS, OLD_ENTRY_ID, old_entry, old_view, paused
from tests.takeover.old_integration import old_integration
from tests.test_wind_sun import _sensor as wind_and_sun, _set as turn_wind_and_sun, berlin

__all__ = ["berlin"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


@pytest.fixture(autouse=True)
def surroundings(hass: HomeAssistant, tmp_path: Any) -> Iterator[None]:
    """Have the old integration on disk, a folder for blueprints, and no storage files of homes that are gone."""
    hass.config.config_dir = str(tmp_path)
    with patch.object(integration, "_stored_subentry_ids", return_value=set()), old_integration(hass):
        yield


@pytest.fixture(autouse=True)
async def unload(hass: HomeAssistant) -> Any:
    """Unload what a test set up, whose timers would outlive it."""
    yield
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY):
            await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


async def _run_old(hass: HomeAssistant, *entries: MockConfigEntry) -> None:
    for entry in entries:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _choose(hass: HomeAssistant) -> dict[str, Any]:
    """Open the setup and choose to move."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"][0] == "takeover"
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "takeover"}))


async def _go_on(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any] | None = None) -> Any:
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], user_input or {}))


async def _move(hass: HomeAssistant, result: dict[str, Any]) -> dict[str, Any]:
    """Go from the preview to the end."""
    assert result["step_id"] == "takeover_preview"
    result = await _go_on(hass, result)
    assert result["step_id"] == "takeover_confirm"
    assert result["description_placeholders"]["backup_url"] == "/config/backup"
    result = await _go_on(hass, result)
    # Without anything to wait for there is no progress to show
    while result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = dict(await hass.config_entries.flow.async_configure(result["flow_id"]))
    assert result["type"] is FlowResultType.ABORT
    return result


def _account(hass: HomeAssistant) -> ConfigEntry | None:
    return hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, f"tibber_{TEST_USER_ID}")


async def _confirm_issue(hass: HomeAssistant, issue_id: str) -> None:
    assert await async_setup_component(hass, "repairs", {})
    manager = repairs_flow_manager(hass)
    result = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert result["step_id"] == "confirm"
    result = await manager.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


@pytest.mark.usefixtures("mock_api")
async def test_without_the_old_integration_the_menu_is_as_before(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})

    assert "takeover" not in result["menu_options"]


@pytest.mark.usefixtures("mock_api")
async def test_from_the_menu_to_the_notice_that_deletes_the_old_entry(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """The user sees what to change before and after, and can delete the old entry only after a restart."""
    hass_storage["tibber_prices.blueprints"] = {
        "version": 1,
        "minor_version": 1,
        "key": "tibber_prices.blueprints",
        "data": {"selected": ["appliance_smart_plug"]},
    }
    call = {"action": "tibber_prices.get_price", "data": {"entry_id": OLD_ENTRY_ID}}
    assert await async_setup_component(hass, "script", {"script": {"plan": {"alias": "Plan", "sequence": [call]}}})
    await _run_old(hass, old_entry(views=[old_view()]))
    entities = {entity.id for entity in er.async_entries_for_config_entry(er.async_get(hass), OLD_ENTRY_ID)}

    result = await _choose(hass)
    shown = result["description_placeholders"]
    assert "Teststraße 1, BERLIN" in shown["homes"]
    assert "Time-travel views: 1" in shown["homes"]
    assert shown["count"] == "1"
    assert (
        "**Script: Plan**\n- Replace `tibber_prices.get_price` with `electricity_prices.get_price`" in shown["changes"]
    )
    assert "instead of `entry_id`, enter `device_id: " in shown["changes"]
    assert _account(hass) is None

    result = await _move(hass, result)

    assert result["reason"] == "takeover_successful"
    assert "electricity_prices.get_price" in result["description_placeholders"]["changes"]
    account = _account(hass)
    assert account is not None
    assert account.title == "Tibber (test@example.com)"
    assert entities <= {entity.id for entity in er.async_entries_for_config_entry(er.async_get(hass), account.entry_id)}
    assert await async_load_selection(hass) == ["appliance_smart_plug"]
    issues = ir.async_get(hass)
    notice = issues.async_get_issue(DOMAIN, f"takeover_done_{account.entry_id}")
    assert "electricity_prices.get_price" in notice.translation_placeholders["changes"]
    old_entries = f"takeover_old_entries_{account.entry_id}"
    assert issues.async_get_issue(DOMAIN, old_entries) is None

    # What Home Assistant does when it starts
    resume_takeovers(hass)
    assert issues.async_get_issue(DOMAIN, old_entries).translation_key == "takeover_old_entries"

    await _confirm_issue(hass, f"takeover_done_{account.entry_id}")
    await hass.config_entries.async_reload(account.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, f"takeover_done_{account.entry_id}") is None
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID) is not None
    await _confirm_issue(hass, old_entries)
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID) is None
    assert entities <= {entity.id for entity in er.async_entries_for_config_entry(er.async_get(hass), account.entry_id)}


@pytest.mark.usefixtures("mock_api")
async def test_an_old_entry_in_use_again_is_not_deleted(hass: HomeAssistant) -> None:
    await _run_old(hass, old_entry())
    await _move(hass, await _choose(hass))
    resume_takeovers(hass)
    await hass.config_entries.async_set_disabled_by(OLD_ENTRY_ID, None)

    await _confirm_issue(hass, f"takeover_old_entries_{_account(hass).entry_id}")

    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID) is not None


@pytest.mark.usefixtures("mock_api")
async def test_one_of_two_accounts_is_chosen(hass: HomeAssistant) -> None:
    await _run_old(hass, old_entry("a1"), old_entry("b1", home_id="home-9", user_id="user-9"))

    result = await _choose(hass)
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "takeover")
    result = await _move(hass, await _go_on(hass, result, {"account": TEST_USER_ID}))

    # The old integration has to stay for the other one
    assert result["reason"] == "takeover_successful_in_use"
    assert hass.config_entries.async_get_entry("b1").state is ConfigEntryState.LOADED
    resume_takeovers(hass)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_old_entries_{_account(hass).entry_id}")
    assert issue.translation_key == "takeover_old_entries_in_use"


@pytest.mark.usefixtures("mock_api")
async def test_an_account_that_is_here_already_gets_the_homes(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _run_old(hass, old_entry(home_id="home-2"))

    result = await _move(hass, await _choose(hass))
    await hass.async_block_till_done()

    assert result["reason"] == "takeover_successful"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]
    assert OLD_ENTRY_ID in config_entry.subentries


@pytest.mark.usefixtures("mock_api")
async def test_what_is_in_the_way_is_said_before_anything_happens(hass: HomeAssistant) -> None:
    old_entry(version=(1, 2)).add_to_hass(hass)

    result = await _choose(hass)

    assert result["reason"] == "takeover_blocked"
    assert "Update “Tibber Prices & Planning” to version 1.1.0" in result["description_placeholders"]["problems"]


async def test_without_a_connection_nothing_happens(hass: HomeAssistant, mock_api: AsyncMock) -> None:
    await _run_old(hass, old_entry())
    mock_api.side_effect = ElectricityPricesApiClientCommunicationError("no")

    result = await _choose(hass)

    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "takeover_no_connection")


async def test_a_rejected_token_is_asked_for(hass: HomeAssistant, mock_api: AsyncMock) -> None:
    """Also when the one entered first is that of another account."""
    await _run_old(hass, old_entry(token="stale"))
    answer = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientAuthenticationError("no")

    result = await _choose(hass)
    assert (result["step_id"], result["errors"]) == ("takeover_token", None)
    result = await _go_on(hass, result, {"access_token": "wrong"})
    assert result["errors"] == {"base": "auth"}
    mock_api.side_effect = None
    mock_api.return_value = {"viewer": {"userId": "user-9", "homes": []}}
    result = await _go_on(hass, result, {"access_token": "other"})
    assert result["errors"] == {"base": "wrong_account"}
    mock_api.side_effect = answer
    result = await _move(hass, await _go_on(hass, result, {"access_token": TEST_TOKEN}))

    assert result["reason"] == "takeover_successful"
    assert _account(hass).data["access_token"] == TEST_TOKEN


@pytest.mark.usefixtures("mock_api")
async def test_the_preview_names_disabled_homes_and_homes_without_prices(hass: HomeAssistant) -> None:
    old_entry("a1", disabled_by=ConfigEntryDisabler.USER).add_to_hass(hass)
    old_entry("a2", home_id="home-gone").add_to_hass(hass)

    result = await _choose(hass)

    disabled, gone = result["description_placeholders"]["homes"].split("\n- ")
    assert "It will run after the move" in disabled
    assert "Has no prices at the moment" in gone
    assert "Has no prices" not in disabled


def _failing_disable() -> Any:
    original = ConfigEntries.async_set_disabled_by

    async def disable(entries: ConfigEntries, entry_id: str, disabled_by: ConfigEntryDisabler | None) -> bool:
        result = await original(entries, entry_id, disabled_by)
        if disabled_by:
            raise HomeAssistantError(entry_id)
        return result

    return patch.object(ConfigEntries, "async_set_disabled_by", disable)


@pytest.mark.usefixtures("mock_api")
@pytest.mark.parametrize("account_is_here", [False, True])
async def test_after_a_failure_the_user_can_start_again(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    tibber_viewer: dict[str, Any],
    account_is_here: bool,
) -> None:
    """Nothing of the attempt stays, so that the menu offers the move again."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})
    here = [config_entry] * account_is_here
    for entry in here:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await _run_old(hass, old_entry(home_id="home-2"))

    with _failing_disable():
        result = await _move(hass, await _choose(hass))
        await hass.async_block_till_done()

    assert result["reason"] == "takeover_failed"
    assert hass.config_entries.async_entries(DOMAIN) == here
    assert [entry.state for entry in here] == [ConfigEntryState.LOADED] * account_is_here
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID).state is ConfigEntryState.LOADED

    result = await _move(hass, await _choose(hass))

    assert result["reason"] == "takeover_successful"


@pytest.fixture
def two_homes(tibber_viewer: dict[str, Any]) -> None:
    """Have a second home in the account."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})


@pytest.mark.usefixtures("mock_api", "two_homes")
@pytest.mark.parametrize("account_is_here", [False, True], ids=["new-account", "account-here"])
@pytest.mark.parametrize("moment", MOMENTS)
async def test_closing_the_dialog_does_not_stop_the_move(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    moment: str,
    account_is_here: bool,
) -> None:
    """The frontend deletes the flow then, and Home Assistant cancels the task whose progress it shows."""
    for entry in [config_entry] * account_is_here:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await _run_old(hass, old_entry(home_id="home-2"))
    entities = {entity.id for entity in er.async_entries_for_config_entry(er.async_get(hass), OLD_ENTRY_ID)}
    result = await _go_on(hass, await _choose(hass))

    with paused(moment) as pause:
        result = await _go_on(hass, result)
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        await pause.reached.wait()
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_add_executor_job(lambda: None)
        pause.go_on.set()
        await hass.async_block_till_done()

    account = _account(hass)
    assert account is not None
    assert account.state is ConfigEntryState.LOADED
    assert entities <= {entity.id for entity in er.async_entries_for_config_entry(er.async_get(hass), account.entry_id)}
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID).disabled_by is ConfigEntryDisabler.USER
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_done_{account.entry_id}") is not None


@pytest.mark.usefixtures("mock_api")
async def test_a_failure_keeps_an_account_that_had_no_homes(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """The user connected it, with its token, and may be about to add a home."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_remove_subentry(config_entry, next(iter(config_entry.subentries)))
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await _run_old(hass, old_entry())

    with _failing_disable():
        result = await _move(hass, await _choose(hass))
        await hass.async_block_till_done()

    assert result["reason"] == "takeover_failed"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]
    assert config_entry.state is ConfigEntryState.LOADED
    assert not config_entry.subentries


@pytest.mark.usefixtures("mock_api", "two_homes")
async def test_a_home_added_while_the_page_is_open_is_shown_first(hass: HomeAssistant) -> None:
    await _run_old(hass, old_entry("a1"))
    result = await _go_on(hass, await _choose(hass))
    assert result["step_id"] == "takeover_confirm"
    await _run_old(hass, old_entry("a2", home_id="home-2"))

    result = await _go_on(hass, result)

    assert result["step_id"] == "takeover_preview"
    assert result["description_placeholders"]["homes"].count("- **") == 2
    assert _account(hass) is None
    result = await _move(hass, result)
    assert result["reason"] == "takeover_successful"
    assert _account(hass).subentries.keys() == {"a1", "a2"}


@pytest.mark.usefixtures("mock_api")
async def test_a_home_set_up_here_while_the_page_was_open_stops_the_move(hass: HomeAssistant) -> None:
    await _run_old(hass, old_entry())
    result = await _go_on(hass, await _choose(hass))
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"tibber_{TEST_USER_ID}",
        data={"provider": "tibber", "access_token": TEST_TOKEN, "account_id": TEST_USER_ID, "account_name": ""},
        subentries_data=[home_subentry()],
    ).add_to_hass(hass)

    result = await _go_on(hass, result)

    assert result["reason"] == "takeover_blocked"
    assert "set up here already" in result["description_placeholders"]["problems"]


async def _close_and_fail(hass: HomeAssistant, failure: Any) -> None:
    """Close the dialog while prices are fetched, and let the takeover fail after that."""
    result = await _go_on(hass, await _choose(hass))
    with failure, paused("fetching") as pause:
        result = await _go_on(hass, result)
        await pause.reached.wait()
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_add_executor_job(lambda: None)
        pause.go_on.set()
        await hass.async_block_till_done()


@pytest.mark.usefixtures("mock_api")
async def test_a_failure_after_the_dialog_was_closed_leaves_a_notice(hass: HomeAssistant) -> None:
    """Nobody reads the last step then. A later attempt that works takes the notice away."""
    await _run_old(hass, old_entry())

    await _close_and_fail(hass, _failing_disable())

    issue_id = f"takeover_outcome_{OLD_ENTRY_ID}"
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, issue_id).translation_key == "takeover_failed"
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID).state is ConfigEntryState.LOADED

    result = await _move(hass, await _choose(hass))
    await hass.async_block_till_done()

    assert result["reason"] == "takeover_successful"
    assert issues.async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.usefixtures("mock_api")
async def test_an_unfinished_move_after_the_dialog_was_closed_leaves_a_notice(hass: HomeAssistant) -> None:
    """The entities are here and in use, so they cannot go back, and only a restart goes on."""
    await _run_old(hass, old_entry())
    [entity, *_] = er.async_entries_for_config_entry(er.async_get(hass), OLD_ENTRY_ID)
    broken = patch.object(ElectricityPricesTakeover, "check_entities", side_effect=HomeAssistantError)

    with patch.object(move, "entity_sources", return_value={entity.entity_id: {}}):
        await _close_and_fail(hass, broken)

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_outcome_{OLD_ENTRY_ID}")
    assert issue.translation_key == "takeover_unfinished"


@pytest.mark.usefixtures("mock_api")
async def test_a_failure_that_was_read_leaves_no_notice(hass: HomeAssistant) -> None:
    await _run_old(hass, old_entry())

    with _failing_disable():
        result = await _move(hass, await _choose(hass))

    assert result["reason"] == "takeover_failed"
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_outcome_{OLD_ENTRY_ID}") is None


@pytest.mark.usefixtures("mock_api")
@pytest.mark.parametrize("account_is_here", [False, True], ids=["new-account", "account-here"])
async def test_an_unexpected_exception_gives_everything_back(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    account_is_here: bool,
) -> None:
    """Whatever it is, the user learns that nothing changed and can start again."""
    for entry in [config_entry] * account_is_here:
        entry.add_to_hass(hass)
        hass.config_entries.async_remove_subentry(entry, next(iter(entry.subentries)))
        assert await hass.config_entries.async_setup(entry.entry_id)
    await _run_old(hass, old_entry())
    name = ["takeover_entry", "async_take_over_into"][account_is_here]

    with patch.object(takeover_flow, name, side_effect=RuntimeError):
        result = await _move(hass, await _choose(hass))
        await hass.async_block_till_done()

    assert result["reason"] == "takeover_failed"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry] * account_is_here
    assert hass.config_entries.async_get_entry(OLD_ENTRY_ID).state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("mock_api", "berlin")
async def test_a_moved_home_is_asked_for_no_fees_and_starts_without_wind_and_sun(hass: HomeAssistant) -> None:
    """Its prices include the fees, and the forecast is for the user to turn on."""
    await _run_old(hass, old_entry())

    result = await _move(hass, await _choose(hass))
    await hass.async_block_till_done()

    assert result["reason"] == "takeover_successful"
    account = _account(hass)
    menu = await hass.config_entries.subentries.async_init(
        (account.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": OLD_ENTRY_ID}
    )
    assert menu["description_placeholders"]["fees_hint"] == ""
    assert "fees_answer" not in account.subentries[OLD_ENTRY_ID].data["options"]
    assert wind_and_sun(hass) is None
    moved = {state.entity_id for state in hass.states.async_all()}

    await turn_wind_and_sun(hass, account, True)
    assert wind_and_sun(hass) is not None
    await turn_wind_and_sun(hass, account, False)
    assert {state.entity_id for state in hass.states.async_all()} == moved


@pytest.mark.usefixtures("mock_api", "berlin", "two_homes")
async def test_a_home_with_wind_and_sun_keeps_it_when_another_one_moves_in(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """The check of what arrived is about the entities that moved, not about one that only a setting brings."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await turn_wind_and_sun(hass, config_entry, True)
    sensor = wind_and_sun(hass)
    assert sensor is not None
    await _run_old(hass, old_entry(home_id="home-2"))

    result = await _move(hass, await _choose(hass))
    await hass.async_block_till_done()

    assert result["reason"] == "takeover_successful"
    assert wind_and_sun(hass) == sensor


@pytest.mark.usefixtures("mock_api")
async def test_the_entities_of_a_home_that_did_not_move_are_not_listed(hass: HomeAssistant) -> None:
    """They always held minutes and rating_id, so following the list would break what works."""
    exchange = MockConfigEntry(
        domain=DOMAIN,
        title="Exchange",
        unique_id="exchange_public",
        data={"provider": "exchange", "services": ["smard"], "account_id": "public", "account_name": ""},
        subentries_data=[home_subentry(subentry_id="zone", home_id="DE-LU", title="Zone")],
        disabled_by=ConfigEntryDisabler.USER,
    )
    exchange.add_to_hass(hass)
    other = old_entry("b1", home_id="home-9", user_id="user-9")
    await _run_old(hass, old_entry(), other)
    entities = er.async_get(hass)
    keys = {
        "current_interval_price_rating": "level_id",
        "best_price_remaining_minutes": "remaining_minutes",
        "best_price_next_in_minutes": "next_in_minutes",
    }
    for key in keys:
        for name, platform, entry, unique_id in (
            ("zone", DOMAIN, exchange, f"exchange_public_DE-LU_{key}"),
            ("mine", "tibber_prices", hass.config_entries.async_get_entry(OLD_ENTRY_ID), f"{OLD_ENTRY_ID}_{key}"),
            ("later", "tibber_prices", other, f"b1_{key}"),
        ):
            entities.async_get_or_create(
                "sensor",
                platform,
                unique_id,
                config_entry=entry,
                config_subentry_id="zone" if name == "zone" else None,
                suggested_object_id=f"{name}_{key}",
            )
    steps = [
        {"condition": "template", "value_template": f"{{{{ state_attr('sensor.{name}_{key}', '{attribute}') }}}}"}
        for name in ("zone", "mine", "later")
        for key, attribute in keys.items()
    ]
    assert await async_setup_component(hass, "script", {"script": {"plan": {"alias": "Plan", "sequence": steps}}})

    result = await _go_on(hass, await _choose(hass), {"account": TEST_USER_ID})
    before = result["description_placeholders"]["changes"]
    result = await _move(hass, result)
    after = result["description_placeholders"]["changes"]
    await hass.async_block_till_done()
    notice = ir.async_get(hass).async_get_issue(DOMAIN, f"takeover_done_{_account(hass).entry_id}")

    for changes in (before, after, notice.translation_placeholders["changes"]):
        assert all(f"`sensor.mine_{key}`" in changes for key in keys)
        assert "sensor.zone" not in changes
        assert "sensor.later" not in changes
