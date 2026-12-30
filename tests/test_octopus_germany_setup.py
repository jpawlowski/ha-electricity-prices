"""A home at Octopus, from the login to its entities, with the real flow, coordinator and pool."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .test_octopus_germany import CREDENTIALS, GO, OctopusServer, agreement, failure, malo, place, server

__all__ = ["server"]

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T02:05:00+00:00")]


async def _sign_in(hass: HomeAssistant) -> dict[str, Any]:
    """Choose Octopus and enter the login."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "octopus_germany"})
    assert result["type"] is FlowResultType.FORM
    return dict(await flow.async_configure(result["flow_id"], CREDENTIALS))


@pytest.fixture
async def entry(hass: HomeAssistant, server: OctopusServer) -> AsyncIterator[ConfigEntry]:
    """A home with a tariff that is cheap until five in the morning."""
    server.accounts["A-1"] = [place(malo(agreement(GO)))]
    result = await _sign_in(hass)
    assert result["step_id"] == "homes"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"homes": ["10000000001"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    yield result["result"]
    await hass.config_entries.async_unload(result["result"].entry_id)


def _states(hass: HomeAssistant, entry: ConfigEntry) -> dict[str | None, str]:
    return {
        entity.translation_key: state.state
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if (state := hass.states.get(entity.entity_id))
    }


async def test_the_home_shows_its_tariff_with_a_calculated_level(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """14.28 ct at 3:05 is far below the average of the three days before; there is nothing to enter by hand."""
    assert entry.state is ConfigEntryState.LOADED
    assert entry.unique_id == "octopus_germany_4711"
    assert entry.title == "Octopus Energy Germany (user@example.com)"
    states = _states(hass, entry)
    assert float(states["current_interval_price"]) == 14.28
    assert states["current_interval_price_level"] == "very_cheap"
    assert "grid_company" in {
        entity.translation_key for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }

    [home] = entry.subentries
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "home"), context={"source": SOURCE_RECONFIGURE, "subentry_id": home}
    )
    assert "price_components" in result["menu_options"]
    # The tariff comes with fees and taxes, and the feed-in price cannot start from an exchange price
    assert result["description_placeholders"] == {"fees_hint": ""}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"next_step_id": "feed_in"})
    assert "does not tell the exchange price" in result["description_placeholders"]["start"]


async def test_wrong_credentials_keep_the_form_open(hass: HomeAssistant, server: OctopusServer) -> None:
    """With a message about the credentials."""
    server.login_errors = [failure("KT-CT-1134")]

    result = await _sign_in(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "auth"}


async def test_the_login_can_be_replaced(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The form is the one of this source."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    assert result["step_id"] == "reconfigure_octopus_germany"
    result = await flow.async_configure(result["flow_id"], CREDENTIALS)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()


async def test_diagnostics_hide_who_and_where(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """They end up in public issues."""
    text = str(await async_get_config_entry_diagnostics(hass, entry))

    for private in ("secret", "user@example.com", "10000000001", "Teststraße", "A-1", "Netz GmbH", "4711"):
        assert private not in text
