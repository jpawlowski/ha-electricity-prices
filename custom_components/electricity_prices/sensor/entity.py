"""Sensor entity for electricity_prices."""

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, override

from custom_components.electricity_prices.const import PRICE_UNIT_BASE
from custom_components.electricity_prices.entity import ElectricityPricesEntity
from custom_components.electricity_prices.utils.currency import get_price_unit, get_price_unit_choice
from homeassistant.components.sensor import SensorEntity, SensorEntityDescription

if TYPE_CHECKING:
    from custom_components.electricity_prices.logic.interval import ElectricityPricesInterval
    from custom_components.electricity_prices.utils.currency import ElectricityPricesPriceUnit


@dataclass(frozen=True, kw_only=True)
class ElectricityPricesSensorEntityDescription(SensorEntityDescription):
    """Describes a price sensor by the quarter hour it shows, counted from the current one."""

    interval_offset: int
    always_base_unit: bool = False
    """Whether the sensor ignores the unit chosen for the home."""


class ElectricityPricesSensor(SensorEntity, ElectricityPricesEntity):
    """Price of one quarter hour relative to now."""

    entity_description: ElectricityPricesSensorEntityDescription
    _unrecorded_attributes = frozenset({"energy_price", "tax"})

    @property
    def _interval(self) -> ElectricityPricesInterval | None:
        return self.coordinator.data.interval_at(self.coordinator.time.now(), self.entity_description.interval_offset)

    @property
    def _unit(self) -> ElectricityPricesPriceUnit | None:
        if (currency := self.coordinator.data.currency) is None:
            return None
        if self.entity_description.always_base_unit:
            return get_price_unit(PRICE_UNIT_BASE, currency)
        return get_price_unit(get_price_unit_choice(self.coordinator.subentry.data, currency), currency)

    def _shown(self, price: float | None) -> float | None:
        return unit.convert(price) if (unit := self._unit) else None

    @property
    @override
    def native_value(self) -> float | None:
        """Return the price, or None where the source has none."""
        return self._shown(interval.total) if (interval := self._interval) else None

    @property
    @override
    def native_unit_of_measurement(self) -> str | None:
        """Return the unit, which is unknown until the first price."""
        return unit.name if (unit := self._unit) else None

    @property
    @override
    def suggested_display_precision(self) -> int | None:
        """Return the decimals that show the price in full."""
        return unit.precision if (unit := self._unit) else None

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the parts the price consists of."""
        interval = self._interval
        return {
            "energy_price": self._shown(interval.energy) if interval else None,
            "tax": self._shown(interval.tax) if interval else None,
        }
