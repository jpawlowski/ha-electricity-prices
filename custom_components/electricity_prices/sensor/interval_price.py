"""Descriptions of the sensors for the price of a single quarter hour."""

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

from .entity import ElectricityPricesSensorEntityDescription

ENTITY_DESCRIPTIONS: tuple[ElectricityPricesSensorEntityDescription, ...] = (
    ElectricityPricesSensorEntityDescription(
        key="current_interval_price",
        translation_key="current_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=4,
        interval_offset=0,
    ),
    ElectricityPricesSensorEntityDescription(
        key="next_interval_price",
        translation_key="next_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        suggested_display_precision=4,
        interval_offset=1,
    ),
    ElectricityPricesSensorEntityDescription(
        key="previous_interval_price",
        translation_key="previous_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        entity_registry_enabled_default=False,
        suggested_display_precision=4,
        interval_offset=-1,
    ),
)
