"""
What a house will consume and what its sun will bring, for every quarter hour ahead.

model.py has the result and what it says about itself, consumption.py learns an ordinary day from the meters, and
solar.py puts the forecasts of the sun onto quarter hours. Energy is in kWh, moments are in UTC.
"""

from .consumption import MeterReadings, Meters, build_consumption_profile
from .model import Household, Origin, Part, Problem, ProblemKind, quarter_hours_between
from .outlook import build_household
from .solar import SolarForecast, SolarOutlook, combine_forecasts, parse_forecast

__all__ = [
    "Household",
    "MeterReadings",
    "Meters",
    "Origin",
    "Part",
    "Problem",
    "ProblemKind",
    "SolarForecast",
    "SolarOutlook",
    "build_consumption_profile",
    "build_household",
    "combine_forecasts",
    "parse_forecast",
    "quarter_hours_between",
]
