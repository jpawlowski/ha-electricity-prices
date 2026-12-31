"""The runtime setting entities reach the calculated periods when they are restored, and stop when they are disabled."""

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import CONF_BEST_PRICE_FLEX, DOMAIN, get_default_options
from custom_components.electricity_prices.logic.period_handlers.day_pattern import detect_day_patterns
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.components.homeassistant import DOMAIN as HOMEASSISTANT_DOMAIN, SERVICE_UPDATE_ENTITY
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import ATTR_ENTITY_ID, EVENT_STATE_CHANGED, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry

if TYPE_CHECKING:
    from collections.abc import Iterator
    from zoneinfo import ZoneInfo

VIEW = "01JTESTVIEW1"
DURATION = "best_price_period_duration"
PRICE = "current_interval_price"
# Home and view, and number and switch, each once: what is particular to one of them does not depend on the other
OVERRIDES = [
    pytest.param(
        TEST_HOME_SUBENTRY_ID, "number", "best_price_flex_override", "set_value", {"value": 33}, id="number-of-a-home"
    ),
    pytest.param(VIEW, "switch", "best_price_enable_relaxation_override", "turn_off", {}, id="switch-of-a-view"),
]

pytestmark = [
    pytest.mark.usefixtures("entity_registry_enabled_by_default"),
    pytest.mark.freeze_time("2026-12-29T15:05:00+00:00"),
]


@pytest.fixture
async def entry(
    hass: HomeAssistant, berlin: ZoneInfo, config_entry: MockConfigEntry, mock_api: AsyncMock
) -> MockConfigEntry:
    """Set up a home and a time-travel view of the day before, with the setting entities enabled."""
    view = ConfigSubentryDataWithId(
        subentry_id=VIEW,
        subentry_type=SUBENTRY_TYPE_TIME_TRAVEL,
        unique_id=f"{TEST_HOME_ID}_hist_d-1h0m0",
        title="Yesterday",
        data={"home_id": TEST_HOME_ID, "virtual_time_offset_mode": "days", "virtual_time_offset_days": -1},
    )
    # So little flex finds only a part of the night, unless the relaxation widens it, which one of the settings turns off
    options = get_default_options("EUR")
    options["flexibility_settings"][CONF_BEST_PRICE_FLEX] = 2
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=config_entry.title,
        unique_id=config_entry.unique_id,
        data=dict(config_entry.data),
        subentries_data=[home_subentry(options=options), view],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass: HomeAssistant, entry: MockConfigEntry, subentry_id: str, key: str) -> str:
    """Return the entity of a home or view by its key."""
    (entity_id,) = (
        entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.config_subentry_id == subentry_id and entity.unique_id.endswith(f"_{key}")
    )
    return entity_id


def _state(hass: HomeAssistant, entity_id: str) -> str:
    """Return the state of an entity that exists."""
    state = hass.states.get(entity_id)
    assert state is not None
    return state.state


def _shown_periods(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, tuple[str, dict[str, Any]]]:
    """Return state and attributes of all entities that show a best or peak price period."""
    return {
        state.entity_id: (state.state, dict(state.attributes))
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if entity.domain in ("sensor", "binary_sensor")
        and ("best_price" in entity.unique_id or "peak_price" in entity.unique_id)
        and (state := hass.states.get(entity.entity_id)) is not None
    }


@pytest.fixture
def calculations() -> Iterator[Mock]:
    """Count the calculations: each one looks for the day patterns once."""
    with patch(
        "custom_components.electricity_prices.coordinator.data_transformation.detect_day_patterns",
        side_effect=detect_day_patterns,
    ) as detect:
        yield detect


@pytest.mark.parametrize(("subentry_id", "platform", "key", "action", "data"), OVERRIDES)
async def test_a_restored_override_counts_after_a_reload(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    subentry_id: str,
    platform: str,
    key: str,
    action: str,
    data: dict[str, Any],
) -> None:
    """The periods are those of the override again, from the first state of the sensor on."""
    duration = _entity_id(hass, entry, subentry_id, DURATION)
    before = _state(hass, duration)
    override = _entity_id(hass, entry, subentry_id, key)
    await hass.services.async_call(platform, action, {ATTR_ENTITY_ID: override, **data}, blocking=True)
    expected = _state(hass, duration)
    shown = _shown_periods(hass, entry)
    assert expected != before

    seen: list[str] = []

    @callback
    def record(event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == duration and new is not None and new.state != STATE_UNAVAILABLE:
            seen.append(new.state)

    hass.bus.async_listen(EVENT_STATE_CHANGED, record)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert _state(hass, duration) == expected
    assert _shown_periods(hass, entry) == shown
    assert set(seen) == {expected}

    assert await async_setup_component(hass, HOMEASSISTANT_DOMAIN, {})
    await hass.services.async_call(
        HOMEASSISTANT_DOMAIN, SERVICE_UPDATE_ENTITY, {ATTR_ENTITY_ID: [duration]}, blocking=True
    )
    assert _state(hass, duration) == expected


async def test_all_overrides_together_cost_one_calculation(
    hass: HomeAssistant, entry: MockConfigEntry, calculations: Mock
) -> None:
    """Restoring them costs one per home and view on top of that of the first update, disabling them one."""
    calculations.reset_mock()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert calculations.call_count == 2 * len(entry.subentries)

    calculations.reset_mock()
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.config_subentry_id == VIEW and entity.domain in ("number", "switch"):
            registry.async_update_entity(entity.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert calculations.call_count == 1


@pytest.mark.parametrize(("subentry_id", "platform", "key", "action", "data"), OVERRIDES)
async def test_the_option_counts_again_once_the_override_is_disabled(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    subentry_id: str,
    platform: str,
    key: str,
    action: str,
    data: dict[str, Any],
) -> None:
    """Disabling the entity gives the setting back to the options right away."""
    duration = _entity_id(hass, entry, subentry_id, DURATION)
    before = _state(hass, duration)
    override = _entity_id(hass, entry, subentry_id, key)
    await hass.services.async_call(platform, action, {ATTR_ENTITY_ID: override, **data}, blocking=True)
    assert _state(hass, duration) != before

    er.async_get(hass).async_update_entity(override, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()

    assert _state(hass, duration) == before


@pytest.mark.parametrize("subentry_id", [TEST_HOME_SUBENTRY_ID, VIEW])
async def test_a_home_the_source_no_longer_has_stays_without_prices(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    tibber_viewer: dict[str, Any],
    hass_storage: dict[str, Any],
    subentry_id: str,
) -> None:
    """Restoring, changing or disabling an override does not bring back the prices stored before."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass_storage[f"{DOMAIN}.{entry.entry_id}_{subentry_id}"]["data"]["account"]["homes"].clear()
    tibber_viewer["homes"].clear()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    price = _entity_id(hass, entry, subentry_id, PRICE)
    override = _entity_id(hass, entry, subentry_id, "best_price_flex_override")
    shown = _shown_periods(hass, entry)
    assert _state(hass, price) == STATE_UNKNOWN
    assert _state(hass, _entity_id(hass, entry, subentry_id, DURATION)) == STATE_UNKNOWN

    await hass.services.async_call("number", "set_value", {ATTR_ENTITY_ID: override, "value": 33}, blocking=True)
    assert _state(hass, price) == STATE_UNKNOWN
    assert _shown_periods(hass, entry) == shown

    er.async_get(hass).async_update_entity(override, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _state(hass, price) == STATE_UNKNOWN
    assert _shown_periods(hass, entry) == shown


async def test_a_failed_setup_leaves_no_setting_entities_behind(
    hass: HomeAssistant, entry: MockConfigEntry, calculations: Mock, caplog: pytest.LogCaptureFixture
) -> None:
    """The next setup finds nothing loaded and works."""
    override = _entity_id(hass, entry, TEST_HOME_SUBENTRY_ID, "best_price_flex_override")
    before = _state(hass, override)
    # The first updates of home and view work, the calculation with the overrides does not
    calculations.side_effect = [{}, {}, RuntimeError]
    assert not await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert _state(hass, override) == STATE_UNAVAILABLE

    calculations.side_effect = detect_day_patterns
    caplog.clear()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, override) == before
    assert [record.getMessage() for record in caplog.records if record.levelname == "ERROR"] == []


async def test_a_new_home_counts_its_days_in_its_own_time_zone_at_once(
    hass: HomeAssistant, config_entry: MockConfigEntry, mock_api: AsyncMock
) -> None:
    """Home Assistant runs in another time zone than the home, and the account is not fetched yet."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    shown = _shown_periods(hass, config_entry)

    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert shown
    assert _shown_periods(hass, config_entry) == shown
