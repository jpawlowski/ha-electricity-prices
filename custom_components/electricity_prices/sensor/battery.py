"""The three sensors of a battery."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    DOMAIN,
    INTEGRATION_VERSION,
    get_display_unit_factor,
    get_display_unit_string,
)
from custom_components.electricity_prices.coordinator.battery import ElectricityPricesBatteryCoordinator
from custom_components.electricity_prices.entity_utils.battery import battery_identifier, describe_plan, reason_text
from custom_components.electricity_prices.entity_utils.device import BATTERY_MODEL_ID, entity_unique_id
from custom_components.electricity_prices.logic.battery import State
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.translations import get_attribution
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator.battery import ElectricityPricesBatteryPlan
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True, kw_only=True)
class ElectricityPricesBatterySensorDescription(SensorEntityDescription):
    """A sensor of a battery and how to read it from the plan."""

    value_fn: Callable[[ElectricityPricesBatteryPlan, int], Any]
    """Takes the plan and the step that runs now."""


def _next_change(data: ElectricityPricesBatteryPlan, now: int) -> datetime | None:
    return next((data.plan.steps[change.index].start for change in data.plan.changes if change.index > now), None)


BATTERY_SENSORS = (
    ElectricityPricesBatterySensorDescription(
        key="battery_recommendation",
        translation_key="battery_recommendation",
        device_class=SensorDeviceClass.ENUM,
        options=[state.value for state in State],
        value_fn=lambda data, now: data.plan.steps[now].state.value,
    ),
    ElectricityPricesBatterySensorDescription(
        key="battery_next_change",
        translation_key="battery_next_change",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_next_change,
    ),
    ElectricityPricesBatterySensorDescription(
        key="battery_expected_saving",
        translation_key="battery_expected_saving",
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=2,
        value_fn=lambda data, _now: round(data.plan.saving, 4),
    ),
)


class ElectricityPricesBatterySensor(CoordinatorEntity[ElectricityPricesBatteryCoordinator], SensorEntity):
    """One of the sensors of a battery."""

    _attr_has_entity_name = True
    # The plan is long and renewed every quarter hour
    _unrecorded_attributes = frozenset({"plan", "soc_forecast", "updated_at", "inputs", "reason", "price_unit"})
    entity_description: ElectricityPricesBatterySensorDescription

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: ElectricityPricesBatteryCoordinator,
        description: ElectricityPricesBatterySensorDescription,
    ) -> None:
        """Sit on the device of the battery, which is reached through that of its home."""
        super().__init__(coordinator)
        self.entity_description = description
        home = coordinator.home.home_config
        language = hass.config.language or "en"
        self._attr_unique_id = f"{entity_unique_id(home.unique_id, coordinator.subentry_id)}_{description.key}"
        self._attr_attribution = get_attribution(language, home.data_credit)
        if description.device_class is SensorDeviceClass.MONETARY:
            self._attr_native_unit_of_measurement = get_home_currency(coordinator.config_entry, home)
        self._attr_device_info = DeviceInfo(
            entry_type=DeviceEntryType.SERVICE,
            identifiers={battery_identifier(home.unique_id, coordinator.subentry_id)},
            name=coordinator.title,
            manufacturer=home.source_name(language),
            model_id=BATTERY_MODEL_ID,
            sw_version=INTEGRATION_VERSION,
            via_device_id=dr.async_get_device_id_by_identifier(
                hass, (DOMAIN, home.unique_id), config_entry_id=coordinator.config_entry.entry_id
            ),
        )

    def _step(self) -> int | None:
        return None if self.coordinator.data is None else self.coordinator.data.index_at(dt_util.utcnow())

    @property
    def available(self) -> bool:
        """Return whether there is a plan for now, or the first one is still being made."""
        return self.coordinator.last_update_success and (self.coordinator.data is None or self._step() is not None)

    @property
    def native_value(self) -> Any:
        """Return what the plan says for now."""
        if (now := self._step()) is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data, now)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Give the card the whole plan, on the recommendation."""
        if self.entity_description.key != "battery_recommendation" or (now := self._step()) is None:
            return None
        data = self.coordinator.data
        home = self.coordinator.home.home_config
        currency = get_home_currency(self.coordinator.config_entry, home)
        factor = get_display_unit_factor(home)
        unit = get_display_unit_string(home, currency)
        language = self.hass.config.language or "en"
        reason = next(change.reason for change in reversed(data.plan.changes) if change.index <= now)
        return {
            "reason": reason_text(reason, factor, unit, language),
            **describe_plan(data.plan, factor, home.time_zone),
            "price_unit": unit,
            "updated_at": data.updated_at.isoformat(),
            "inputs": {
                "consumption": data.household.consumption.origin.value,
                "sun": data.household.sun.origin.value,
            },
        }
