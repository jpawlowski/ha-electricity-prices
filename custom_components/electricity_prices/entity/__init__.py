"""Base entities shared by every platform of the integration."""

from .base import ElectricityPricesEntity
from .config_entity import ElectricityPricesConfigEntity

__all__ = ["ElectricityPricesConfigEntity", "ElectricityPricesEntity"]
