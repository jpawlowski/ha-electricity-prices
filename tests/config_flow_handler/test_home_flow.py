"""Adding a home to a connected account and changing its settings, through Home Assistant's subentry flow interface."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api import ElectricityPricesApiClientAuthenticationError
from custom_components.electricity_prices.const import (
    CONF_CURRENCY_DISPLAY_MODE,
    DISPLAY_MODE_BASE,
    DISPLAY_MODE_SUBUNIT,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
    get_default_options,
)
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry

SETTINGS_PAGES = [
    pytest.param("general_settings", {"extended_descriptions": True}, id="general"),
    pytest.param("display_settings", {"currency_display_mode": "base"}, id="display"),
    pytest.param("current_interval_price_rating", {"price_rating_threshold_low": -20}, id="rating"),
    pytest.param("price_level", {"price_level_gap_tolerance": 3}, id="level"),
    pytest.param("volatility", {"volatility_threshold_moderate": 10}, id="volatility"),
    pytest.param("best_price", {"flexibility_settings": {"best_price_flex": 25}}, id="best-price"),
    pytest.param("peak_price", {"flexibility_settings": {"peak_price_flex": -25}}, id="peak-price"),
    pytest.param("price_trend", {"price_trend_threshold_rising": 5}, id="trend"),
]


async def _start_adding(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Start adding a home from the entry's page."""
    return dict(
        await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER}
        )
    )


async def _open(
    hass: HomeAssistant, entry: MockConfigEntry, page: str, subentry_id: str = TEST_HOME_SUBENTRY_ID
) -> dict[str, Any]:
    """Open a page of a home's settings menu."""
    result = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    assert result["type"] is FlowResultType.MENU
    return dict(await hass.config_entries.subentries.async_configure(result["flow_id"], {"next_step_id": page}))


def _filled_in(schema: Any, changes: dict[str, Any]) -> dict[str, Any]:
    """Return what the frontend submits: every field with its default, except for the changes."""
    return {
        str(key): _filled_in(field.schema, changes.get(key, {}))
        if isinstance(field, section)
        else changes.get(key, key.default())
        for key, field in schema.schema.items()
    }


def _options(entry: MockConfigEntry, subentry_id: str = TEST_HOME_SUBENTRY_ID) -> dict[str, Any]:
    return dict(ElectricityPricesHomeConfig(entry, entry.subentries[subentry_id]).options)


@pytest.mark.integration
async def test_a_second_home_is_added_and_set_up(
    hass: HomeAssistant, init_integration: MockConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    """Only the home that is not there yet is offered; adding it gives it a device and entities."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "appNickname": "Cabin"})

    result = await _start_adding(hass, init_integration)
    assert result["step_id"] == "user"
    [field] = result["data_schema"].schema.values()
    assert field.config["options"] == [{"value": "home-2", "label": "Cabin"}]
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"home_id": "home-2"})
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    [added] = [subentry for subentry in init_integration.subentries.values() if subentry.unique_id == "home-2"]
    assert added.title == "Cabin"
    assert dict(added.data) == {
        "home_id": "home-2",
        "home": {**home_subentry(home_id="home-2")["data"]["home"], "name": "Cabin"},
        "options": {**get_default_options("EUR"), "automatic_taxes": False},
    }
    assert init_integration.state is ConfigEntryState.LOADED
    assert added.subentry_id in init_integration.runtime_data.homes


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_nothing_to_add_when_every_home_is_there(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """An account whose homes are all set up offers none."""
    config_entry.add_to_hass(hass)

    result = await _start_adding(hass, config_entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api")
async def test_a_home_without_contract_cannot_be_added(
    hass: HomeAssistant, config_entry: MockConfigEntry, tibber_viewer: dict[str, Any]
) -> None:
    """The form stays open and says which home has no contract."""
    tibber_viewer["homes"].append({**tibber_viewer["homes"][0], "id": "home-2", "currentSubscription": None})
    config_entry.add_to_hass(hass)
    result = await _start_adding(hass, config_entry)

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"home_id": "home-2"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"home_id": "no_active_subscription"}
    assert result["description_placeholders"] == {"provider": "Tibber", "homes": "Teststraße 1, Berlin"}


@pytest.mark.integration
async def test_a_rejected_token_stops_adding_a_home(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """The flow has no token to ask for, so it ends with the reason."""
    mock_api.side_effect = ElectricityPricesApiClientAuthenticationError("Invalid access token")
    config_entry.add_to_hass(hass)

    result = await _start_adding(hass, config_entry)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "auth"


@pytest.mark.integration
@pytest.mark.parametrize(("page", "changes"), SETTINGS_PAGES)
async def test_a_page_saves_its_change_and_returns_to_the_menu(
    hass: HomeAssistant, init_integration: MockConfigEntry, page: str, changes: dict[str, Any]
) -> None:
    """What was changed reaches the running home without a reload; all other settings stay."""
    before = _options(init_integration)
    running = init_integration.runtime_data
    result = await _open(hass, init_integration, page)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == page

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _filled_in(result["data_schema"], changes)
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"
    after = _options(init_integration)
    for key, value in changes.items():
        assert after[key] == (before[key] | value if isinstance(value, dict) else value)
        assert after[key] != before[key]
    assert {key: after[key] for key in before if key not in changes} == {
        key: value for key, value in before.items() if key not in changes
    }
    assert init_integration.runtime_data is running
    assert dict(running.homes[TEST_HOME_SUBENTRY_ID].coordinator.home_config.options) == after


@pytest.mark.integration
async def test_settings_belong_to_one_home(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Changing one home leaves the other one, and what it is, alone."""
    config_entry.add_to_hass(hass)
    second = home_subentry(subentry_id="01JTESTHOME2", home_id="home-2", title="Cabin")
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="tibber_two", data=dict(config_entry.data), subentries_data=[home_subentry(), second]
    )
    entry.add_to_hass(hass)
    result = await _open(hass, entry, "general_settings", "01JTESTHOME2")

    await hass.config_entries.subentries.async_configure(result["flow_id"], {"extended_descriptions": True})

    assert _options(entry, "01JTESTHOME2")["extended_descriptions"] is True
    assert _options(entry)["extended_descriptions"] is False
    assert entry.subentries["01JTESTHOME2"].data["home_id"] == "home-2"
    assert entry.subentries["01JTESTHOME2"].title == "Cabin"


@pytest.mark.integration
async def test_a_changed_display_unit_is_announced_for_the_home(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The notice names the home, and each home has its own."""
    result = await _open(hass, init_integration, "display_settings")

    await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_CURRENCY_DISPLAY_MODE: "base"})

    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"currency_display_mode_changed_{init_integration.entry_id}_{TEST_HOME_SUBENTRY_ID}"
    )
    assert issue is not None
    assert issue.translation_placeholders == {"home_name": "Teststraße 1, Berlin"}


@pytest.mark.integration
async def test_an_enabled_setting_entity_locks_its_field(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The page says that an entity of this home manages the setting."""
    registry = er.async_get(hass)
    unique_id = f"{init_integration.unique_id}_{TEST_HOME_ID}_best_price_flex_override"
    entity_id = registry.async_get_entity_id("number", DOMAIN, unique_id)
    assert entity_id is not None
    registry.async_update_entity(entity_id, disabled_by=None)

    result = await _open(hass, init_integration, "best_price")

    assert "1 field is managed" in result["description_placeholders"]["override_warning"]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("home", "expected"),
    [
        pytest.param({"currency": "NOK"}, DISPLAY_MODE_BASE, id="nok-in-kroner"),
        pytest.param({"currency": "EUR"}, DISPLAY_MODE_SUBUNIT, id="eur-in-cent"),
        pytest.param({"currency": None, "country": "NO"}, DISPLAY_MODE_BASE, id="norwegian-home"),
        pytest.param({"currency": None, "country": None}, DISPLAY_MODE_SUBUNIT, id="unknown-home"),
    ],
)
async def test_reset_replaces_every_setting(hass: HomeAssistant, home: dict[str, Any], expected: str) -> None:
    """A reset leaves nothing of the old settings, and picks the display unit that fits the home's currency."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "tibber"},
        subentries_data=[home_subentry(home=home, options={"left_over": 1, "extended_descriptions": True})],
    )
    entry.add_to_hass(hass)
    result = await _open(hass, entry, "reset_to_defaults")

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"confirm_reset": True})

    assert result["reason"] == "reset_successful"
    assert _options(entry) == get_default_options(home["currency"] or ("NOK" if home["country"] else "EUR"))
    assert _options(entry)[CONF_CURRENCY_DISPLAY_MODE] == expected


@pytest.mark.integration
async def test_reset_takes_the_currency_of_the_running_home(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The prices of a loaded home know its currency better than what was stored when it was added."""
    init_integration.runtime_data.homes[TEST_HOME_SUBENTRY_ID].coordinator.data["currency"] = "NOK"
    result = await _open(hass, init_integration, "reset_to_defaults")

    await hass.config_entries.subentries.async_configure(result["flow_id"], {"confirm_reset": True})

    assert _options(init_integration)[CONF_CURRENCY_DISPLAY_MODE] == DISPLAY_MODE_BASE


@pytest.mark.integration
async def test_an_unconfirmed_reset_changes_nothing(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Without the check mark, the settings stay."""
    config_entry.add_to_hass(hass)
    before = _options(config_entry)
    result = await _open(hass, config_entry, "reset_to_defaults")

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"confirm_reset": False})

    assert result["reason"] == "reset_cancelled"
    assert _options(config_entry) == before


@pytest.mark.integration
@pytest.mark.parametrize(
    ("language", "expected"),
    [
        pytest.param("en", "Status: Sensor is disabled", id="english"),
        pytest.param("de", "Status: Sensor ist deaktiviert", id="german"),
    ],
)
async def test_status_of_a_disabled_chart_sensor_is_translated(
    hass: HomeAssistant, config_entry: MockConfigEntry, language: str, expected: str
) -> None:
    """Without the sensor enabled, the step explains how to enable it, translated."""
    hass.config.language = language
    config_entry.add_to_hass(hass)

    result = await _open(hass, config_entry, "chart_data_export")

    assert result["type"] is FlowResultType.FORM
    assert expected in result["description_placeholders"]["sensor_status_info"]


@pytest.mark.integration
async def test_the_menu_can_be_closed(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """The last menu item ends the flow."""
    config_entry.add_to_hass(hass)

    result = await _open(hass, config_entry, "finish")

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "finished"
