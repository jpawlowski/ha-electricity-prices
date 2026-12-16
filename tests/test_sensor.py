"""Tests for the sensors, their device and the diagnostics."""

from datetime import UTC, datetime
import json

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.json import json_dumps

from .tibber import HOME_ID, USER_ID, cents_of, price_of


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_the_three_quarter_hours_around_now(hass: HomeAssistant) -> None:
    """Each sensor shows its quarter hour, with the unit of the contract and the parts of the price."""
    for name, start in (
        ("previous", datetime(2026, 12, 9, 6, 45, tzinfo=UTC)),
        ("current", datetime(2026, 12, 9, 7, 0, tzinfo=UTC)),
        ("next", datetime(2026, 12, 9, 7, 15, tzinfo=UTC)),
    ):
        state = hass.states.get(f"sensor.cabin_{name}_electricity_price")
        assert float(state.state) == cents_of(start)
        assert state.attributes["unit_of_measurement"] == "ct/kWh"
        assert state.attributes["energy_price"] + state.attributes["tax"] == pytest.approx(cents_of(start), abs=0.02)


@pytest.mark.usefixtures("init_integration")
async def test_the_energy_dashboard_gets_the_base_unit(hass: HomeAssistant) -> None:
    """The dashboard would read cents as euros."""
    state = hass.states.get("sensor.cabin_current_electricity_price_energy_dashboard")

    assert float(state.state) == price_of(datetime(2026, 12, 9, 7, 0, tzinfo=UTC))
    assert state.attributes["unit_of_measurement"] == "€/kWh"


async def test_a_home_is_one_device_of_its_subentry(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Device and entities carry the IDs of account and home, so they survive adding the home again."""
    subentry_id = next(iter(init_integration.subentries))
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), init_integration.entry_id)
    entity = er.async_get(hass).async_get("sensor.cabin_current_electricity_price")

    assert [(device.name, device.identifiers) for device in devices] == [
        ("Cabin", {(DOMAIN, f"tibber_{USER_ID}_{HOME_ID}")})
    ]
    assert entity.config_subentry_id == subentry_id
    assert entity.unique_id == f"tibber_{USER_ID}_{HOME_ID}_current_interval_price"


async def test_diagnostics_keep_the_account_private(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Prices are in the download; the token, the account, the home and its name are not."""
    diagnostics = await async_get_config_entry_diagnostics(hass, init_integration)
    text = json_dumps(diagnostics)

    assert len(json.loads(text)["channels"][0]["prices"]) == 3 * 96
    assert [secret for secret in ("test-token", USER_ID, HOME_ID, "Cabin") if secret in text] == []


async def test_diagnostics_work_for_an_entry_that_is_not_loaded(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A failed setup is when diagnostics are needed most."""
    config_entry.add_to_hass(hass)

    assert (await async_get_config_entry_diagnostics(hass, config_entry))["channels"] == []
