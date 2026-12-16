"""Sensor entity for electricity_prices."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from custom_components.electricity_prices.entity import ElectricityPricesEntity
from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.const import UnitOfEnergy

if TYPE_CHECKING:
    from custom_components.electricity_prices.logic.interval import ElectricityPricesInterval


@dataclass(frozen=True, kw_only=True)
class ElectricityPricesSensorEntityDescription(SensorEntityDescription):
    """Describes a price sensor by the quarter hour it shows, counted from the current one."""

    interval_offset: int


class ElectricityPricesSensor(SensorEntity, ElectricityPricesEntity):
    """Price of one quarter hour relative to now."""

    entity_description: ElectricityPricesSensorEntityDescription
    _unrecorded_attributes = frozenset({"energy_price", "tax"})

    @property
    def _interval(self) -> ElectricityPricesInterval | None:
        return self.coordinator.data.interval_at(self.coordinator.now(), self.entity_description.interval_offset)

    @property
    @override
    def native_value(self) -> float | None:
        """Return the price, or None where the source has none."""
        return interval.total if (interval := self._interval) else None

    @property
    @override
    def native_unit_of_measurement(self) -> str | None:
        """Return the currency per kWh, which is unknown until the first price."""
        currency = self.coordinator.data.currency
        return f"{currency}/{UnitOfEnergy.KILO_WATT_HOUR}" if currency else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the parts the price consists of."""
        interval = self._interval
        return {
            "energy_price": interval.energy if interval else None,
            "tax": interval.tax if interval else None,
        }
