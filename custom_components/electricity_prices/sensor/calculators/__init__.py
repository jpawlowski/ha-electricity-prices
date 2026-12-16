"""
Calculator classes for Electricity Prices sensor value calculations.

This package contains specialized calculator classes that handle different types
of sensor value calculations. Each calculator focuses on one calculation pattern
(interval-based, rolling hour, daily statistics, etc.).

All calculators inherit from BaseCalculator and have access to coordinator data.
"""

from .base import ElectricityPricesBaseCalculator
from .daily_stat import ElectricityPricesDailyStatCalculator
from .interval import ElectricityPricesIntervalCalculator
from .metadata import ElectricityPricesMetadataCalculator
from .rolling_hour import ElectricityPricesRollingHourCalculator
from .time_travel import ElectricityPricesTimeTravelCalculator
from .timing import ElectricityPricesTimingCalculator
from .trend import ElectricityPricesTrendCalculator
from .volatility import ElectricityPricesVolatilityCalculator
from .window_24h import ElectricityPricesWindow24hCalculator

__all__ = [
    "ElectricityPricesBaseCalculator",
    "ElectricityPricesDailyStatCalculator",
    "ElectricityPricesIntervalCalculator",
    "ElectricityPricesMetadataCalculator",
    "ElectricityPricesRollingHourCalculator",
    "ElectricityPricesTimeTravelCalculator",
    "ElectricityPricesTimingCalculator",
    "ElectricityPricesTrendCalculator",
    "ElectricityPricesVolatilityCalculator",
    "ElectricityPricesWindow24hCalculator",
]
