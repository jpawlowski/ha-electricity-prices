"""Creating a time-travel view, walked through Home Assistant's subentry flow interface."""

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import (
    CONF_HEADLESS,
    CONF_HOME_ID,
    CONF_REALISTIC_TOMORROW,
    CONF_TOMORROW_ARRIVAL_HOUR,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    CONF_VIRTUAL_TIME_OFFSET_HOURS,
    CONF_VIRTUAL_TIME_OFFSET_MINUTES,
    CONF_VIRTUAL_TIME_OFFSET_MODE,
    CONF_VIRTUAL_TIME_OFFSET_YEARS,
    DEFAULT_HEADLESS,
    DEFAULT_REALISTIC_TOMORROW,
    DEFAULT_TOMORROW_ARRIVAL_HOUR,
    DOMAIN,
)
from custom_components.electricity_prices.time_travel import MODE_DAYS, SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry

pytestmark = pytest.mark.freeze_time("2026-12-06T11:00:00+00:00")


async def _offset_form(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Start a view for the entry and pick the day offset mode."""
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_TIME_TRAVEL), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_MODE: MODE_DAYS}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "offset"
    return dict(result)


@pytest.mark.integration
async def test_view_flow_creates_a_view_seven_days_back(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """A seven-day offset creates one view on the entry, stored as a negative offset with the default behaviour."""
    config_entry.add_to_hass(hass)
    result = await _offset_form(hass, config_entry)

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    [subentry] = config_entry.get_subentries_of_type(SUBENTRY_TYPE_TIME_TRAVEL)
    assert subentry.unique_id == f"{TEST_HOME_ID}_hist_d-7h0m0"
    assert subentry.title == "Teststraße 1, Berlin (7 days ago)"
    assert dict(subentry.data) == {
        CONF_HOME_ID: TEST_HOME_ID,
        CONF_VIRTUAL_TIME_OFFSET_MODE: MODE_DAYS,
        CONF_VIRTUAL_TIME_OFFSET_DAYS: -7,
        CONF_VIRTUAL_TIME_OFFSET_YEARS: 0,
        CONF_VIRTUAL_TIME_OFFSET_HOURS: 0,
        CONF_VIRTUAL_TIME_OFFSET_MINUTES: 0,
        CONF_REALISTIC_TOMORROW: DEFAULT_REALISTIC_TOMORROW,
        CONF_TOMORROW_ARRIVAL_HOUR: DEFAULT_TOMORROW_ARRIVAL_HOUR,
        CONF_HEADLESS: DEFAULT_HEADLESS,
    }


@pytest.mark.integration
async def test_view_flow_refuses_a_view_without_offset(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """A view with no offset at all would mirror the live home, so the form asks for one."""
    config_entry.add_to_hass(hass)
    result = await _offset_form(hass, config_entry)

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: 0})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_time_offset"}
    assert list(config_entry.subentries) == [TEST_HOME_SUBENTRY_ID]


@pytest.mark.integration
async def test_view_flow_aborts_on_a_duplicate_view(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """A second view with the same offset aborts instead of creating a twin."""
    config_entry.add_to_hass(hass)
    first = await _offset_form(hass, config_entry)
    await hass.config_entries.subentries.async_configure(first["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7})
    second = await _offset_form(hass, config_entry)

    result = await hass.config_entries.subentries.async_configure(
        second["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(config_entry.get_subentries_of_type(SUBENTRY_TYPE_TIME_TRAVEL)) == 1


@pytest.mark.integration
async def test_a_view_of_a_running_home_gets_its_own_device_and_entities(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Adding a view reloads the entry: the home keeps its entities, the view gets its own under its subentry."""
    entity_registry = er.async_get(hass)
    before = {
        entity.unique_id for entity in er.async_entries_for_config_entry(entity_registry, init_integration.entry_id)
    }

    result = await _offset_form(hass, init_integration)
    await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7})
    await hass.async_block_till_done()

    [view] = init_integration.get_subentries_of_type(SUBENTRY_TYPE_TIME_TRAVEL)
    view_id = view.subentry_id
    entities = er.async_entries_for_config_entry(entity_registry, init_integration.entry_id)
    assert init_integration.state is ConfigEntryState.LOADED
    assert {entity.unique_id for entity in entities if entity.config_subentry_id == TEST_HOME_SUBENTRY_ID} == before
    view_entities = [entity for entity in entities if entity.config_subentry_id == view_id]
    assert view_entities
    prefix = f"{init_integration.unique_id}_{TEST_HOME_ID}_{view_id}_"
    assert all(entity.unique_id.startswith(prefix) for entity in view_entities)
    assert init_integration.runtime_data.views[view_id].coordinator.is_time_travel
    assert not init_integration.runtime_data.homes[TEST_HOME_SUBENTRY_ID].coordinator.is_time_travel


@pytest.mark.integration
async def test_with_several_homes_the_view_asks_which_one(hass: HomeAssistant) -> None:
    """The view stores the selected home and takes its name; both homes can have a view of the same day."""
    cabin = home_subentry(subentry_id="01JTESTHOME2", home_id="home-2", title="Cabin")
    entry = MockConfigEntry(domain=DOMAIN, data={"provider": "tibber"}, subentries_data=[home_subentry(), cabin])
    entry.add_to_hass(hass)

    for home_id in (TEST_HOME_ID, "home-2"):
        result = await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_TIME_TRAVEL), context={"source": SOURCE_USER}
        )
        assert result["step_id"] == "home"
        for user_input in (
            {CONF_HOME_ID: home_id},
            {CONF_VIRTUAL_TIME_OFFSET_MODE: MODE_DAYS},
            {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7},
        ):
            result = await hass.config_entries.subentries.async_configure(result["flow_id"], user_input)
        assert result["type"] is FlowResultType.CREATE_ENTRY

    views = entry.get_subentries_of_type(SUBENTRY_TYPE_TIME_TRAVEL)
    assert {(view.data[CONF_HOME_ID], view.title) for view in views} == {
        (TEST_HOME_ID, "Teststraße 1, Berlin (7 days ago)"),
        ("home-2", "Cabin (7 days ago)"),
    }


@pytest.mark.integration
async def test_a_reconfigured_view_stays_with_its_home(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    """Moving the offset changes title and unique ID, not the home."""
    config_entry.add_to_hass(hass)
    result = await _offset_form(hass, config_entry)
    await hass.config_entries.subentries.async_configure(result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -7})
    [view] = config_entry.get_subentries_of_type(SUBENTRY_TYPE_TIME_TRAVEL)

    result = await config_entry.start_subentry_reconfigure_flow(hass, view.subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_VIRTUAL_TIME_OFFSET_DAYS: -14}
    )

    assert result["reason"] == "reconfigure_successful"
    assert view.data[CONF_HOME_ID] == TEST_HOME_ID
    assert view.unique_id == f"{TEST_HOME_ID}_hist_d-14h0m0"
    assert view.title == "Teststraße 1, Berlin (14 days ago)"


@pytest.mark.integration
async def test_an_account_without_homes_has_nothing_to_view(hass: HomeAssistant) -> None:
    """The flow says that a home comes first."""
    entry = MockConfigEntry(domain=DOMAIN, data={"provider": "tibber"})
    entry.add_to_hass(hass)

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_TYPE_TIME_TRAVEL), context={"source": SOURCE_USER}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_home"
