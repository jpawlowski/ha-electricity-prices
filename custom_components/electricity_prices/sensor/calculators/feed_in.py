"""Calculator for the sensors of the feed-in price."""

from statistics import fmean

from custom_components.electricity_prices.const import get_display_precision, get_display_unit_factor

from .base import ElectricityPricesBaseCalculator


class ElectricityPricesFeedInCalculator(ElectricityPricesBaseCalculator):
    """What the household gets for feeding into the grid, now and over a day."""

    def get_price(self, *, interval_offset: int = 0, in_base_unit: bool = False) -> float | None:
        """Return the feed-in price of the current interval, or of one after it."""
        interval = self.find_interval_at_offset(interval_offset) or {}
        price = interval.get("feed_in")
        return price if in_base_unit or price is None else self._in_display_unit(price)

    def get_difference(self) -> float | None:
        """Return how much more a kilowatt hour from the grid costs right now than one fed into it brings."""
        interval = self.find_interval_at_offset(0) or {}
        if interval.get("feed_in") is None:
            return None
        return self._in_display_unit(interval["total"] - interval["feed_in"])

    def get_daily(self, day_offset: int, statistic: str) -> float | None:
        """Return the `lowest`, `highest` or `average` feed-in price of a day."""
        if not self.coordinator_data:
            return None
        prices = [
            price for interval in self.get_intervals(day_offset) if (price := interval.get("feed_in")) is not None
        ]
        if not prices:
            return None
        return self._in_display_unit({"lowest": min, "highest": max, "average": fmean}[statistic](prices))

    def _in_display_unit(self, price: float) -> float:
        return round(price * get_display_unit_factor(self.home_config), get_display_precision(self.home_config))
