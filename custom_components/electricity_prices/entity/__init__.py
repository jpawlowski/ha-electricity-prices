"""
Entity package for electricity_prices.

Architecture:
    All platform entities inherit from (PlatformEntity, ElectricityPricesEntity).
    MRO order matters — platform-specific class first, then the integration base.
    Entities read data from coordinator.data and NEVER call the API client directly.
    Unique IDs follow the pattern: {entry.unique_id}_{subentry.unique_id}_{description.key}

See entity/base.py for the ElectricityPricesEntity base class.
"""

from .base import ElectricityPricesEntity

__all__ = ["ElectricityPricesEntity"]
