"""The attributes of the price rating sensors carry one pair of names."""

import pytest

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_energy_charts_setup import entry
from .test_feed_in import _save

__all__ = ["entry"]


@pytest.mark.integration
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
@pytest.mark.freeze_time("2026-12-29T09:05:00+00:00")
async def test_rating_sensors_name_the_rating_alike(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The names level_id and level_value belong to the price level sensors."""
    await _save(hass, entry, enabled=True, components=[])

    names = {
        item.translation_key: {"level_id", "level_value", "rating_id", "rating_value"} & set(state.attributes)
        for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if (item.translation_key or "").endswith("_price_rating") and (state := hass.states.get(item.entity_id))
    }

    a_day = {key for key, found in names.items() if not found}
    assert a_day == {"yesterday_price_rating", "today_price_rating", "tomorrow_price_rating"}
    assert all(found == {"rating_id", "rating_value"} for key, found in names.items() if key not in a_day)
