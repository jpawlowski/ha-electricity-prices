"""A stand-in for tibber_prices that creates its devices and entities the way 1.1.0 does."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from pytest_homeassistant.common import MockModule, MockPlatform, mock_config_flow, mock_integration, mock_platform

from homeassistant.components.number import RestoreNumber
from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry, ConfigFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .common import HOME_DEVICE_NAME, OLD_DOMAIN

SENSORS = ("current_interval_price", "next_interval_price")
NUMBER = "best_price_flex_override"


class _Entity:
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str, view_id: str | None) -> None:
        scope = f"{view_id}_" if view_id else ""
        self._attr_unique_id = f"{entry.entry_id}_{scope}{key}"
        self._attr_name = key
        self._attr_translation_key = key
        self._attr_device_info = _device_info(entry, view_id)


class _Sensor(_Entity, SensorEntity):
    _attr_native_value = 1
    # As every price has it in cents
    _attr_suggested_display_precision = 2


class _Number(_Entity, RestoreNumber):
    _attr_native_value = 15
    _attr_native_max_value = 50

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.async_write_ha_state()


def _device_info(entry: ConfigEntry, view_id: str | None) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(OLD_DOMAIN, f"{entry.unique_id}_{view_id}" if view_id else str(entry.unique_id))},
        name=entry.subentries[view_id].title if view_id else HOME_DEVICE_NAME,
        sw_version="1.1.0",
    )


@contextmanager
def old_integration(hass: HomeAssistant, on_setup: Callable[[ConfigEntry], None] | None = None) -> Iterator[None]:
    """Install it, so that Home Assistant finds it."""

    async def setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        if on_setup:
            on_setup(entry)
        dr.async_get(hass).async_get_or_create_from_info(
            config_entry_id=entry.entry_id, device_info=_device_info(entry, None)
        )
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor", "number"])
        return True

    async def unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        return await hass.config_entries.async_unload_platforms(entry, ["sensor", "number"])

    def platform(entity_class: Any, keys: tuple[str, ...]) -> MockPlatform:
        async def setup_platform(hass: HomeAssistant, entry: ConfigEntry, add: AddConfigEntryEntitiesCallback) -> None:
            for view_id in (None, *entry.subentries):
                add([entity_class(entry, key, view_id) for key in keys], config_subentry_id=view_id)

        return MockPlatform(async_setup_entry=setup_platform)

    class Flow(ConfigFlow):
        VERSION = 1
        MINOR_VERSION = 3

    mock_integration(
        hass, MockModule(OLD_DOMAIN, async_setup_entry=setup_entry, async_unload_entry=unload_entry), built_in=False
    )
    mock_platform(hass, f"{OLD_DOMAIN}.config_flow", built_in=False)
    mock_platform(hass, f"{OLD_DOMAIN}.sensor", platform(_Sensor, SENSORS), built_in=False)
    mock_platform(hass, f"{OLD_DOMAIN}.number", platform(_Number, (NUMBER,)), built_in=False)
    with mock_config_flow(OLD_DOMAIN, Flow):
        yield
