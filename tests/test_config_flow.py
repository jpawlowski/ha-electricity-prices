"""Tests for connecting Tibber, adding homes and replacing the token."""

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices import async_setup_entry
from custom_components.electricity_prices.const import CONF_CHANNEL_ID, CONF_PRICE_UNIT, DOMAIN, SUBENTRY_TYPE_HOME
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .tibber import HOME_ID, OTHER_HOME_ID, USER_ID, FakeTibber, home

SETUP_ENTRY = "custom_components.electricity_prices.async_setup_entry"


async def _submit_token(hass: HomeAssistant, access: str = " new-token ") -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "tibber"
    return await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: access})


async def test_every_chosen_home_becomes_a_subentry(hass: HomeAssistant, tibber: FakeTibber) -> None:
    """The flow offers homes with a contract and sets up those the user picked."""
    tibber.homes += [home(OTHER_HOME_ID, "Flat", status="running"), home("home-3", "Sold")]

    result = await _submit_token(hass)
    assert result["step_id"] == "homes"
    options = next(iter(result["data_schema"].schema.values())).config["options"]
    assert [option["value"] for option in options] == [HOME_ID, OTHER_HOME_ID]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": []})
    assert result["errors"] == {"homes": "no_home_selected"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": [HOME_ID, OTHER_HOME_ID]})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == f"tibber_{USER_ID}"
    assert entry.data[CONF_ACCESS_TOKEN] == "new-token"
    assert [subentry.title for subentry in entry.subentries.values()] == ["Cabin", "Flat"]


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"error_code": "UNAUTHENTICATED"}, "invalid_auth"),
        ({"error_code": "RATE_LIMITED"}, "rate_limited"),
        ({"error_code": "INTERNAL"}, "service_error"),
        ({"exception": TimeoutError()}, "cannot_connect"),
        ({"homes": []}, "no_homes"),
    ],
)
async def test_the_form_says_why_a_token_does_not_work(
    hass: HomeAssistant, tibber: FakeTibber, change: dict[str, Any], error: str
) -> None:
    """Each failure has its own message, and the flow goes on once the cause is gone."""
    working = {name: getattr(tibber, name) for name in change}
    for name, value in change.items():
        setattr(tibber, name, value)

    result = await _submit_token(hass)
    assert result["errors"] == {"base": error}

    for name, value in working.items():
        setattr(tibber, name, value)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "token"})
    assert result["step_id"] == "homes"


@pytest.mark.usefixtures("init_integration")
async def test_an_account_is_set_up_once(hass: HomeAssistant) -> None:
    """A second entry for the same account would fetch everything twice."""
    result = await _submit_token(hass)

    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")


async def test_a_home_can_be_added_later(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber: FakeTibber
) -> None:
    """Only homes that are not set up are offered, and the new one gets its entities right away."""
    flows = hass.config_entries.subentries
    handler = (init_integration.entry_id, SUBENTRY_TYPE_HOME)
    result = await flows.async_init(handler, context={"source": SOURCE_USER})
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "no_homes")

    tibber.homes.append(home(OTHER_HOME_ID, "Flat", status="running"))
    result = await flows.async_init(handler, context={"source": SOURCE_USER})
    result = await flows.async_configure(result["flow_id"], {CONF_CHANNEL_ID: OTHER_HOME_ID})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get("sensor.flat_current_electricity_price") is not None


async def test_the_unit_of_a_home_can_be_changed(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """The form starts with the unit in use, and the sensors follow the choice."""
    subentry_id = next(iter(init_integration.subentries))
    result = await init_integration.start_subentry_reconfigure_flow(hass, subentry_id)
    assert next(iter(result["data_schema"].schema)).default() == "subunit"

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_PRICE_UNIT: "base"})
    await hass.async_block_till_done()

    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reconfigure_successful")
    state = hass.states.get("sensor.cabin_current_electricity_price")
    assert state.attributes["unit_of_measurement"] == "€/kWh"
    assert init_integration.subentries[subentry_id].data[CONF_CHANNEL_ID] == HOME_ID


@pytest.mark.parametrize(
    ("start_flow", "reason"),
    [
        ("start_reauth_flow", "reauth_successful"),
        ("start_reconfigure_flow", "reconfigure_successful"),
    ],
)
async def test_a_new_token_reloads_once(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber: FakeTibber, start_flow: str, reason: str
) -> None:
    """A token of another account is refused; one of the same account takes effect through a single reload."""
    tibber.user_id = "somebody-else"
    result = await getattr(init_integration, start_flow)(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new-token"})
    assert result["reason"] == "wrong_account"
    assert init_integration.data[CONF_ACCESS_TOKEN] == "test-token"

    tibber.user_id = USER_ID
    with patch(SETUP_ENTRY, wraps=async_setup_entry) as setup_entry:
        result = await getattr(init_integration, start_flow)(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new-token"})
        await hass.async_block_till_done()

    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, reason)
    assert init_integration.data[CONF_ACCESS_TOKEN] == "new-token"
    assert setup_entry.call_count == 1


async def test_a_new_token_revives_an_entry_that_failed_to_set_up(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber: FakeTibber
) -> None:
    """A failed entry has no update listener, so the flow itself has to reload it."""
    tibber.error_code = "UNAUTHENTICATED"
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR

    tibber.error_code = None
    result = hass.config_entries.flow.async_progress()[0]
    await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new-token"})
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.LOADED
