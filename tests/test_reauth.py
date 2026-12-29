"""Replacing the token of an account, with more than one connected."""

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState, ConfigFlowResult
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

INTEGRATION = "custom_components.electricity_prices"
VALIDATE = f"{INTEGRATION}.config_flow_handler.user_flow.async_check_credentials"


def _account(account_id: str) -> ElectricityPricesAccount:
    return ElectricityPricesAccount(id=account_id, name="login", homes=(ElectricityPricesHome(id="home"),))


def _add_entry(hass: HomeAssistant, account_id: str, token: str | None) -> MockConfigEntry:
    """Add an entry for an account, with its token."""
    data = {"provider": "tibber", "account_id": account_id}
    if token is not None:
        data[CONF_ACCESS_TOKEN] = token
    entry = MockConfigEntry(domain=DOMAIN, entry_id=account_id, unique_id=f"tibber_{account_id}", data=data)
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def two_accounts(hass: HomeAssistant) -> tuple[MockConfigEntry, MockConfigEntry]:
    """Two different Tibber accounts."""
    return (
        _add_entry(hass, "account_a", "old_token_a"),
        _add_entry(hass, "account_b", "token_b"),
    )


async def _start(hass: HomeAssistant, entry: MockConfigEntry, reason: str) -> ConfigFlowResult:
    """Ask for a new token, after the price source rejected it or because the user wants to."""
    return await (entry.start_reauth_flow(hass) if reason == "reauth" else entry.start_reconfigure_flow(hass))


@pytest.mark.integration
@pytest.mark.parametrize("reason", ["reauth", "reconfigure"])
async def test_a_new_token_of_the_same_account_is_stored(
    hass: HomeAssistant,
    reason: str,
    two_accounts: tuple[MockConfigEntry, MockConfigEntry],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A new token of account A updates and reloads its entry, and leaves account B alone."""
    entry_a, entry_b = two_accounts
    entry_a.add_update_listener(AsyncMock())
    result = await _start(hass, entry_a, reason)
    assert result["step_id"] == f"{reason}_tibber"

    with (
        patch(VALIDATE, AsyncMock(return_value=(_account("account_a"), None))),
        patch(f"{INTEGRATION}.async_setup_entry", AsyncMock(return_value=True)),
        patch(f"{INTEGRATION}.async_unload_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "new_token_a"})
        await hass.async_block_till_done()

        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == f"{reason}_successful"
        assert entry_a.data[CONF_ACCESS_TOKEN] == "new_token_a"
        assert entry_b.data[CONF_ACCESS_TOKEN] == "token_b"
        assert entry_a.state is ConfigEntryState.LOADED
        assert "has an update listener" not in caplog.text

        for entry in two_accounts:
            await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
@pytest.mark.parametrize("reason", ["reauth", "reconfigure"])
async def test_a_token_of_another_account_is_refused(
    hass: HomeAssistant, reason: str, two_accounts: tuple[MockConfigEntry, MockConfigEntry]
) -> None:
    """A token of account B is refused for the entry of account A, which keeps its token."""
    entry_a, _ = two_accounts
    result = await _start(hass, entry_a, reason)

    with patch(VALIDATE, AsyncMock(return_value=(_account("account_b"), None))):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ACCESS_TOKEN: "token_b"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "wrong_account"}
    assert entry_a.data[CONF_ACCESS_TOKEN] == "old_token_a"


@pytest.mark.integration
async def test_an_entry_without_token_never_borrows_another_accounts_token(hass: HomeAssistant) -> None:
    """An entry without its own token asks for reauthentication instead of using the token of another entry."""
    _add_entry(hass, "account_b", "token_b")
    entry = _add_entry(hass, "account_a", None)

    assert not await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [flow["context"]["entry_id"] for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)] == [
        entry.entry_id
    ]
    assert all(
        flow["context"]["source"] == SOURCE_REAUTH
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    )
