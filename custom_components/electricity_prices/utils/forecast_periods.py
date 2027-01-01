"""
The best and peak price periods worked out from predicted prices.

They are kept in `coordinator.data["forecastPeriods"]`, apart from those of the published prices, and only name what is to
come: a guess never makes a period the running one, which switches devices.
Source: docs/development/decisions/20270101-periods-from-the-forecast.md
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService


def upcoming_forecast_periods(
    data: dict[str, Any] | None, period_type: str, *, time: ElectricityPricesTimeService
) -> list[dict[str, Any]]:
    """Return the predicted periods that have not begun, each marked `forecast`; none from a forecast that is too old."""
    predicted = (data or {}).get("forecastPeriods")
    if not predicted or time.now() >= predicted["valid_until"]:
        return []
    return [period for period in predicted.get(period_type, []) if period["start"] > time.now()]
