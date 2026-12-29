"""The runtime setting entities reach the calculated periods when they are restored, and stop when they are disabled."""

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator.data_transformation import ElectricityPricesDataTransformer
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from homeassistant.config_entries import ConfigSubentryDataWithId
from homeassistant.const import ATTR_ENTITY_ID, EVENT_STATE_CHANGED, STATE_UNAVAILABLE
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from tests.conftest import TEST_HOME_ID, TEST_HOME_SUBENTRY_ID, home_subentry

if TYPE_CHECKING:
    from zoneinfo import ZoneInfo

    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator

VIEW = "01JTESTVIEW1"
DURATION = "best_price_period_duration"
OVERRIDES = [
    pytest.param("number", "best_price_flex_override", "set_value", {"value": 33}, id="number"),
    pytest.param("switch", "best_price_enable_relaxation_override", "turn_off", {}, id="switch"),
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
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=config_entry.title,
        unique_id=config_entry.unique_id,
        data=dict(config_entry.data),
        subentries_data=[home_subentry(), view],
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


def _coordinator(entry: MockConfigEntry, subentry_id: str) -> ElectricityPricesDataUpdateCoordinator:
    """Return the coordinator of a home or view."""
    data = entry.runtime_data
    return (data.homes | data.views)[subentry_id].coordinator


def _periods(entry: MockConfigEntry, subentry_id: str) -> dict[str, Any]:
    """Return the calculated periods of a home or view."""
    return _coordinator(entry, subentry_id).data["pricePeriods"]


@pytest.mark.parametrize("subentry_id", [TEST_HOME_SUBENTRY_ID, VIEW])
@pytest.mark.parametrize(("platform", "key", "action", "data"), OVERRIDES)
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
    periods = _periods(entry, subentry_id)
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
    assert _periods(entry, subentry_id) == periods
    assert set(seen) == {expected}

    await _coordinator(entry, subentry_id).async_refresh()
    assert _state(hass, duration) == expected


async def test_restored_overrides_are_applied_once(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """All settings of a home together cost one calculation, on top of the one of the first update."""
    invalidate = ElectricityPricesDataTransformer.invalidate_config_cache
    with patch.object(
        ElectricityPricesDataTransformer, "invalidate_config_cache", autospec=True, side_effect=invalidate
    ) as invalidated:
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

    assert invalidated.call_count == len(entry.runtime_data.homes) + len(entry.runtime_data.views)


@pytest.mark.parametrize("subentry_id", [TEST_HOME_SUBENTRY_ID, VIEW])
@pytest.mark.parametrize(("platform", "key", "action", "data"), OVERRIDES)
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
