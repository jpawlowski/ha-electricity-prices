"""Descriptions of the sensors for the price of a single quarter hour."""

from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass

from .entity import ElectricityPricesSensorEntityDescription

ENTITY_DESCRIPTIONS: tuple[ElectricityPricesSensorEntityDescription, ...] = (
    ElectricityPricesSensorEntityDescription(
        key="current_interval_price",
        translation_key="current_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        interval_offset=0,
    ),
    # The energy dashboard takes every price per kWh for the currency's base unit, whatever its unit says.
    ElectricityPricesSensorEntityDescription(
        key="current_interval_price_base",
        translation_key="current_interval_price_base",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        interval_offset=0,
        always_base_unit=True,
    ),
    ElectricityPricesSensorEntityDescription(
        key="next_interval_price",
        translation_key="next_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        interval_offset=1,
    ),
    ElectricityPricesSensorEntityDescription(
        key="previous_interval_price",
        translation_key="previous_interval_price",
        device_class=SensorDeviceClass.MONETARY,
        entity_registry_enabled_default=False,
        interval_offset=-1,
    ),
)
