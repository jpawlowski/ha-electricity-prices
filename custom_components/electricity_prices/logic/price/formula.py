"""What a household pays for a kilowatt hour, worked out from the price at the exchange."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self

QUARTERS = (1, 2, 3, 4)
MINUTES_PER_DAY = 24 * 60
MINUTES_PER_INTERVAL = 15

PRICE_DECIMALS = 6


@dataclass(frozen=True, slots=True)
class ElectricityPricesDailyWindow:
    """A time of day, in minutes from midnight. An end at or before the start is on the next day."""

    start: int
    end: int

    @classmethod
    def parse(cls, text: str) -> Self:
        """
        Read a window such as "17:00-20:00" or "22:00-06:00"; "24:00" is the end of the day.

        Raises:
            ValueError: If the text is no window, is empty, or does not start and end on a quarter hour.

        """
        start, separator, end = text.replace("–", "-").partition("-")
        window = cls(_parse_minutes(start), _parse_minutes(end))
        if not separator or window.start in (window.end, MINUTES_PER_DAY):
            msg = f"Not a time window: {text!r}"
            raise ValueError(msg)
        return window

    def __str__(self) -> str:
        """Return the window the way it is entered."""
        return f"{_format_minutes(self.start)}-{_format_minutes(self.end)}"

    def intervals(self) -> set[int]:
        """Return the quarter hours of the day in the window, each by its start in minutes."""
        end = self.end if self.end > self.start else self.end + MINUTES_PER_DAY
        return {minute % MINUTES_PER_DAY for minute in range(self.start, end, MINUTES_PER_INTERVAL)}


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesFormula:
    """
    The price components of a contract. Amounts are net, per kWh, in the base unit of the currency.

    Attributes:
        markup_percent: What the supplier adds to the exchange price in percent of it.
        surcharge: Everything with a fixed amount: the supplier's margin, levies, taxes.
        grid_fee: The grid fee, where no window applies.
        low_grid_fee: The grid fee in the low windows.
        high_grid_fee: The grid fee in the high windows.
        low_windows: When the grid is cheap.
        high_windows: When the grid is expensive.
        quarters: The quarters of the year in which the windows apply.
        vat_percent: Value added tax, on all of it.

    """

    markup_percent: float = 0.0
    surcharge: float = 0.0
    grid_fee: float = 0.0
    low_grid_fee: float = 0.0
    high_grid_fee: float = 0.0
    low_windows: tuple[ElectricityPricesDailyWindow, ...] = ()
    high_windows: tuple[ElectricityPricesDailyWindow, ...] = ()
    quarters: frozenset[int] = frozenset(QUARTERS)
    vat_percent: float = 0.0

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> Self:
        """Return the formula stored in the settings of a home; what is missing counts as nothing."""
        amounts = {
            key: float(options.get(key) or 0)
            for key in ("markup_percent", "surcharge", "grid_fee", "low_grid_fee", "high_grid_fee", "vat_percent")
        }
        return cls(
            **amounts,
            low_windows=parse_windows(options.get("low_windows") or ()),
            high_windows=parse_windows(options.get("high_windows") or ()),
            quarters=frozenset(int(quarter) for quarter in options.get("quarters") or QUARTERS),
        )

    def grid_fee_at(self, moment: datetime) -> float:
        """Return the grid fee at a moment, given in the time of the home."""
        if (moment.month - 1) // 3 + 1 in self.quarters:
            minute = moment.hour * 60 + moment.minute // MINUTES_PER_INTERVAL * MINUTES_PER_INTERVAL
            if any(minute in window.intervals() for window in self.high_windows):
                return self.high_grid_fee
            if any(minute in window.intervals() for window in self.low_windows):
                return self.low_grid_fee
        return self.grid_fee

    def total(self, spot: float, moment: datetime) -> float:
        """Return the price to pay for an exchange price at a moment, given in the time of the home."""
        net = spot * (1 + self.markup_percent / 100) + self.surcharge + self.grid_fee_at(moment)
        return round(net * (1 + self.vat_percent / 100), PRICE_DECIMALS)


def parse_windows(texts: Iterable[str]) -> tuple[ElectricityPricesDailyWindow, ...]:
    """Read several windows, see `ElectricityPricesDailyWindow.parse()`."""
    return tuple(ElectricityPricesDailyWindow.parse(text) for text in texts)


def windows_overlap(
    first: Iterable[ElectricityPricesDailyWindow], second: Iterable[ElectricityPricesDailyWindow]
) -> bool:
    """Return whether some quarter hour is in windows of both groups."""
    covered = {minute for window in first for minute in window.intervals()}
    return any(minute in covered for window in second for minute in window.intervals())


def _parse_minutes(text: str) -> int:
    """Return a time of day on a quarter hour in minutes from midnight."""
    text = text.strip()
    if text == "24:00":
        return MINUTES_PER_DAY
    parsed = datetime.strptime(text, "%H:%M")
    minutes = parsed.hour * 60 + parsed.minute
    if minutes % MINUTES_PER_INTERVAL:
        msg = f"Not on a quarter hour: {text!r}"
        raise ValueError(msg)
    return minutes


def _format_minutes(minutes: int) -> str:
    """Return minutes from midnight as a time of day."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
