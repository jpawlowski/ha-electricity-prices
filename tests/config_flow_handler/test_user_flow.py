"""Connecting an account and reauthenticating it, walked through Home Assistant's config flow interface."""

import logging
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from tests.conftest import TEST_HOME_ID

API_ERRORS = [
    pytest.param(ElectricityPricesApiClientAuthenticationError("Invalid access token"), "auth", id="rejected-token"),
    pytest.param(ElectricityPricesApiClientUnreachableError("Connection failed"), "connection", id="unreachable"),
    pytest.param(ElectricityPricesApiClientRateLimitError(60), "rate_limited", id="rate-limited"),
    pytest.param(ElectricityPricesApiClientCommunicationError("Bad gateway"), "service_error", id="server-error"),
    pytest.param(ElectricityPricesApiClientPermissionError("Forbidden"), "service_error", id="forbidden"),
    pytest.param(ElectricityPricesApiClientError("Bad request"), "service_error", id="other-api-error"),
]


async def _submit_token(hass: HomeAssistant, token: str) -> dict[str, Any]:
    """Start a flow from the integration page, choose Tibber and submit a token."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    assert "tibber" in result["menu_options"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "tibber"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "tibber"
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: token}))


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api", "mock_setup_entry")
async def test_user_flow_connects_the_account_with_its_home(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """A valid token lists the account's homes, and submitting creates the entry the shared fixture mirrors."""
    result = await _submit_token(hass, config_entry.data[CONF_ACCESS_TOKEN])
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "homes"

    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": [TEST_HOME_ID]}))

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == config_entry.title
    assert result["data"] == dict(config_entry.data)
    assert result["options"] == {}
    entry = result["result"]
    assert entry.unique_id == config_entry.unique_id
    [created] = entry.subentries.values()
    [expected] = config_entry.subentries.values()
    data = {**expected.data, "options": {**expected.data["options"], "automatic_taxes": False}}
    assert {**created.as_dict(), "subentry_id": None} == {**expected.as_dict(), "subentry_id": None, "data": data}


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_user_flow_sets_up_several_homes(hass: HomeAssistant, tibber_viewer: dict[str, Any]) -> None:
    """Homes with a contract are preselected; each selected one becomes a home of the one entry and runs."""
    [home] = tibber_viewer["homes"]
    tibber_viewer["homes"] += [
        {**home, "id": "home-2", "appNickname": "Cabin"},
        {**home, "id": "home-3", "appNickname": "Sold", "currentSubscription": None},
    ]
    result = await _submit_token(hass, "token")
    [key] = result["data_schema"].schema
    assert key.description == {"suggested_value": [TEST_HOME_ID, "home-2"]}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": [TEST_HOME_ID, "home-2"]})
    await hass.async_block_till_done()

    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.state is ConfigEntryState.LOADED
    assert [subentry.title for subentry in entry.subentries.values()] == ["Teststraße 1, Berlin", "Cabin"]
    assert set(entry.runtime_data.homes) == set(entry.subentries)
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_user_flow_needs_at_least_one_home(hass: HomeAssistant) -> None:
    """Submitting without a home keeps the form open."""
    result = await _submit_token(hass, "token")

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": []})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"homes": "no_home_selected"}


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_user_flow_stops_for_an_account_without_homes(hass: HomeAssistant, tibber_viewer: dict[str, Any]) -> None:
    """There is nothing to select."""
    tibber_viewer["homes"] = []

    result = await _submit_token(hass, "token")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_homes"


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_user_flow_keeps_the_account_out_of_the_debug_log(
    hass: HomeAssistant, config_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """Checking a token logs no address or login, even at debug level."""
    caplog.set_level(logging.DEBUG, logger="custom_components.electricity_prices")

    result = await _submit_token(hass, config_entry.data[CONF_ACCESS_TOKEN])

    assert result["step_id"] == "homes"
    assert "Teststraße" not in caplog.text
    assert config_entry.data["account_name"] not in caplog.text


@pytest.mark.integration
@pytest.mark.parametrize(("error", "expected"), API_ERRORS)
async def test_user_flow_shows_api_errors_on_the_token_form(
    hass: HomeAssistant, mock_api: AsyncMock, error: Exception, expected: str
) -> None:
    """A failed token check keeps the user on the token form with the matching error."""
    mock_api.side_effect = error

    result = await _submit_token(hass, "token")

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "tibber"
    assert result["errors"] == {"base": expected}


@pytest.mark.integration
@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_flow_recovers_after_an_api_error(hass: HomeAssistant, mock_api: AsyncMock) -> None:
    """Once the API answers again, the same flow goes on to the home selection."""
    side_effect = mock_api.side_effect
    mock_api.side_effect = ElectricityPricesApiClientUnreachableError("Connection failed")
    result = await _submit_token(hass, "token")
    assert result["errors"] == {"base": "connection"}

    mock_api.side_effect = side_effect
    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "token"}))

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "homes"


@pytest.mark.integration
async def test_user_flow_turns_an_unexpected_error_into_unknown(hass: HomeAssistant, mock_api: AsyncMock) -> None:
    """An exception nobody planned for keeps the user on the token form with the 'unknown' error."""
    mock_api.side_effect = RuntimeError("boom")

    result = await _submit_token(hass, "token")

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("subscription", "expected"),
    [
        pytest.param(None, "no_active_subscription", id="no-contract"),
        pytest.param(
            {
                "id": "s",
                "status": "ended",
                "validFrom": "2020-01-01T00:00:00+01:00",
                "validTo": "2021-01-01T00:00:00+01:00",
            },
            "subscription_expired",
            id="ended-contract",
        ),
    ],
)
@pytest.mark.usefixtures("mock_api")
async def test_user_flow_refuses_a_home_without_a_running_contract(
    hass: HomeAssistant, tibber_viewer: dict[str, Any], subscription: dict[str, Any] | None, expected: str
) -> None:
    """A home whose contract never started or has ended cannot be added."""
    [home] = tibber_viewer["homes"]
    home["currentSubscription"] = subscription
    result = await _submit_token(hass, "token")

    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": [home["id"]]}))

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "homes"
    assert result["errors"] == {"homes": expected}
    assert result["description_placeholders"]["homes"] == "Teststraße 1, Berlin"
    assert hass.config_entries.async_entries(DOMAIN) == []


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_an_account_can_be_connected_only_once(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Another token of a connected account aborts; more of its homes are added in the entry."""
    config_entry.add_to_hass(hass)

    result = await _submit_token(hass, "another-token")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert result["description_placeholders"] == {"provider": "Tibber"}
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]


@pytest.mark.integration
async def test_reauth_stores_the_new_token_and_reloads_the_entry(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """A new token that belongs to the entry's account replaces the old one, and the entry loads again with it."""
    result = await init_integration.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_tibber"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new-token"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert init_integration.data[CONF_ACCESS_TOKEN] == "new-token"
    assert init_integration.state is ConfigEntryState.LOADED


@pytest.mark.integration
@pytest.mark.parametrize(
    ("error", "expected"), [*API_ERRORS, pytest.param(RuntimeError("boom"), "unknown", id="unexpected-error")]
)
async def test_reauth_shows_api_errors_and_keeps_the_old_token(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock, error: Exception, expected: str
) -> None:
    """A failed token check keeps the reauth form open and the entry's token unchanged."""
    config_entry.add_to_hass(hass)
    old_token = config_entry.data[CONF_ACCESS_TOKEN]
    mock_api.side_effect = error
    result = await config_entry.start_reauth_flow(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new-token"})

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_tibber"
    assert result["errors"] == {"base": expected}
    assert config_entry.data[CONF_ACCESS_TOKEN] == old_token
