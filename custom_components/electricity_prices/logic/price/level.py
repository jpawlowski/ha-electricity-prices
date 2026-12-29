"""Price level of each quarter hour against the average of the three days before it."""

from bisect import bisect_left, insort
from collections import deque
from datetime import datetime, timedelta

from custom_components.electricity_prices.logic.const import (
    PRICE_LEVEL_CHEAP,
    PRICE_LEVEL_EXPENSIVE,
    PRICE_LEVEL_NORMAL,
    PRICE_LEVEL_VERY_CHEAP,
    PRICE_LEVEL_VERY_EXPENSIVE,
)

LEVEL_WINDOW = timedelta(hours=72)
LEVEL_WINDOW_INTERVALS = 288
LEVEL_MIN_COVERAGE = 0.9
"""Share of the window that must have prices; below it the average would describe other days than it claims."""

SPREAD_PERCENTILE = 0.1
"""The spread runs from this share of the window's prices up to the same share below the top."""

SPREAD_SHARE = 0.25
"""Half of the spread already changes levels Tibber states in weeks of large differences, a quarter none."""

VERY_CHEAP_MAX = 0.60
CHEAP_MAX = 0.90
EXPENSIVE_MIN = 1.15
VERY_EXPENSIVE_MIN = 1.40


def classify_level(price: float, average: float, spread: float = 0.0) -> str | None:
    """
    Return the level of `price` against `average`.

    The distance to the average counts against the average itself, or against a quarter of
    `spread` where that is larger: an average near zero would turn tiny differences into the far levels.
    None where both are zero and the price is not, which no scale measures.
    """
    scale = max(abs(average), spread * SPREAD_SHARE)
    if scale == 0:
        return PRICE_LEVEL_NORMAL if price == average else None
    # Equals price / average for a positive average that carries the spread, and keeps "dearer"
    # above 1 for a negative one
    ratio = 1 + (price - average) / scale
    if ratio <= VERY_CHEAP_MAX:
        return PRICE_LEVEL_VERY_CHEAP
    if ratio <= CHEAP_MAX:
        return PRICE_LEVEL_CHEAP
    if ratio < EXPENSIVE_MIN:
        return PRICE_LEVEL_NORMAL
    if ratio < VERY_EXPENSIVE_MIN:
        return PRICE_LEVEL_EXPENSIVE
    return PRICE_LEVEL_VERY_EXPENSIVE


def _percentile(ordered: list[float], share: float) -> float:
    """Return the value at `share` of an ascending list, between its two neighbors."""
    position = share * (len(ordered) - 1)
    below = int(position)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (position - below)


def calculate_levels(prices: list[tuple[datetime, float]]) -> list[str | None]:
    """
    Return the level of every quarter hour, by the rule Tibber applies to its own prices.

    Args:
        prices: Start in UTC and price of each quarter hour, sorted by start.

    Returns:
        One level per price, or None where the 72 hours before it are not covered well enough.

    """
    levels: list[str | None] = []
    window: deque[tuple[datetime, float]] = deque()
    ordered: list[float] = []  # The window's prices, kept ascending for the spread
    for start, price in prices:
        while window and window[0][0] < start - LEVEL_WINDOW:
            del ordered[bisect_left(ordered, window.popleft()[1])]
        if len(window) < LEVEL_WINDOW_INTERVALS * LEVEL_MIN_COVERAGE:
            levels.append(None)
        else:
            spread = _percentile(ordered, 1 - SPREAD_PERCENTILE) - _percentile(ordered, SPREAD_PERCENTILE)
            levels.append(classify_level(price, sum(ordered) / len(ordered), spread))
        window.append((start, price))
        insort(ordered, price)
    return levels
