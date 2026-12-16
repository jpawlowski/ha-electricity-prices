"""Base entity class for electricity_prices."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

if TYPE_CHECKING:
    from homeassistant.helpers.entity import EntityDescription


class ElectricityPricesEntity(CoordinatorEntity[ElectricityPricesDataUpdateCoordinator]):
    """
    Base entity of one price channel: device info, unique ID and attribution.

    Unique ID and device identifier consist of the account and the channel ID of the price source, so they
    survive removing and adding the channel, and two accounts can share a home.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: ElectricityPricesDataUpdateCoordinator,
        entity_description: EntityDescription,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = entity_description
        channel = f"{coordinator.config_entry.unique_id}_{coordinator.subentry.unique_id}"
        self._attr_unique_id = f"{channel}_{entity_description.key}"
        self._attr_attribution = coordinator.provider.attribution
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, channel)},
            name=coordinator.subentry.title,
            manufacturer=coordinator.provider.name,
            entry_type=DeviceEntryType.SERVICE,
        )
