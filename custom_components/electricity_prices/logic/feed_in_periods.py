"""
The best times to feed stored energy into the grid.

Not the best and peak price periods: those compare a price with its average in percent, and a feed-in price is often
around or below zero. This rule only uses differences between prices, so their sign and level do not matter.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
import math
from statistics import fmean
from typing import Any

INTERVAL = timedelta(minutes=15)

DEFAULT_MIN_PERIOD_LENGTH = 60  # minutes
DEFAULT_SHARE = 20  # percent of the spread of a day, counted from its highest price

# A day whose highest and lowest price are closer than this has no time worth waiting for. In the base unit of each
# currency, roughly one euro cent.
MIN_SPREAD = {"CZK": 0.25, "DKK": 0.1, "HUF": 4.0, "NOK": 0.1, "PLN": 0.04, "RON": 0.05, "SEK": 0.1}
DEFAULT_MIN_SPREAD = 0.01

REASON_NO_PRICE = "no_feed_in_price"
REASON_NOT_ABOVE_ZERO = "not_above_zero"
REASON_SPREAD_TOO_SMALL = "spread_too_small"
REASON_TOO_SHORT = "too_short"
REASONS = (REASON_NO_PRICE, REASON_NOT_ABOVE_ZERO, REASON_SPREAD_TOO_SMALL, REASON_TOO_SHORT)

# Prices are floats: the price on the boundary of the share counts
_TOLERANCE = 1e-9


def find_feed_in_periods(
    intervals: Iterable[tuple[datetime, float | None]],
    *,
    currency: str,
    min_length: int = DEFAULT_MIN_PERIOD_LENGTH,
    share: float = DEFAULT_SHARE,
    pays_fixed: Callable[[datetime], bool] = lambda _: False,
) -> tuple[list[dict[str, Any]], dict[date, str]]:
    """
    Return the best times to feed in, and why days have none.

    1. A day qualifies if its highest price is above zero and at least `MIN_SPREAD` above its lowest one. Where every
       price above zero of a day is a fixed payment, only those count: hours without a payment are no reason to wait.
    2. On such a day, the quarter hours within `share` percent of that spread below the highest price are selected.
       None at or below zero.
    3. Selected quarter hours that follow each other form a block, also across midnight.
    4. A block shorter than `min_length` grows by the more valuable quarter hour next to it until it is long enough.
       Only quarter hours above zero of days that qualify count. A block that cannot grow that far is left out.

    Args:
        intervals: Start in the time zone of the home and feed-in price of each quarter hour, None without a price.
        currency: ISO code of the currency the prices are in.
        min_length: Shortest block in minutes.
        share: How selective the rule is, in percent of the spread of a day.
        pays_fixed: Whether the price at a moment is a fixed payment rather than the exchange price.

    Returns:
        The blocks in order, each with `start`, `end`, `duration_minutes`, `price_min`, `price_max` and `price_mean`,
        and for each day without a block the reason, one of `REASONS`.

    """
    days: dict[date, list[tuple[datetime, float]]] = {}
    for start, price in sorted(intervals, key=lambda item: item[0].astimezone(UTC)):
        prices = days.setdefault(start.date(), [])
        if price is not None:
            prices.append((start, price))

    eligible: dict[datetime, tuple[datetime, float]] = {}
    selected: set[datetime] = set()
    reasons: dict[date, str] = {}
    min_spread = MIN_SPREAD.get(currency.upper(), DEFAULT_MIN_SPREAD)
    for day, prices in days.items():
        if not prices:
            reasons[day] = REASON_NO_PRICE
            continue
        highest = max(price for _, price in prices)
        above_zero = [(start, price) for start, price in prices if price > 0]
        only_fixed = all(pays_fixed(start) for start, _ in above_zero)
        spread = highest - min(price for _, price in (above_zero if only_fixed and above_zero else prices))
        if highest <= 0:
            reasons[day] = REASON_NOT_ABOVE_ZERO
            continue
        if spread < min_spread - _TOLERANCE:
            reasons[day] = REASON_SPREAD_TOO_SMALL
            continue
        threshold = highest - spread * share / 100 - _TOLERANCE
        for start, price in prices:
            if price <= 0:
                continue
            moment = start.astimezone(UTC)
            eligible[moment] = start, price
            if price >= threshold:
                selected.add(moment)

    length = math.ceil(timedelta(minutes=min_length) / INTERVAL)
    _grow_short_blocks(selected, eligible, length)

    periods = [_summary(block, eligible) for block in _blocks(selected) if len(block) >= length]
    covered = {day for period in periods for day in _days_of(period)}
    for day in days:
        if day not in covered:
            reasons.setdefault(day, REASON_TOO_SHORT)
    return periods, {day: reason for day, reason in reasons.items() if day not in covered}


def _blocks(moments: set[datetime]) -> list[list[datetime]]:
    """Return the moments as runs of quarter hours that follow each other."""
    blocks: list[list[datetime]] = []
    for moment in sorted(moments):
        if blocks and moment - blocks[-1][-1] == INTERVAL:
            blocks[-1].append(moment)
        else:
            blocks.append([moment])
    return blocks


def _grow_short_blocks(
    selected: set[datetime], eligible: Mapping[datetime, tuple[datetime, float]], length: int
) -> None:
    """Add neighbours to `selected` until no block that still can grow is shorter than `length`."""
    while True:
        # The most valuable block grows first, so that it gets the neighbours two blocks compete for
        short = sorted(
            (block for block in _blocks(selected) if len(block) < length),
            key=lambda block: max(eligible[moment][1] for moment in block),
            reverse=True,
        )
        for block in short:
            neighbours = [moment for moment in (block[0] - INTERVAL, block[-1] + INTERVAL) if moment in eligible]
            if neighbours:
                selected.add(max(neighbours, key=lambda moment: eligible[moment][1]))
                break
        else:
            return


def _summary(block: Sequence[datetime], eligible: Mapping[datetime, tuple[datetime, float]]) -> dict[str, Any]:
    """Return what is known about a block."""
    zone = eligible[block[0]][0].tzinfo
    prices = [eligible[moment][1] for moment in block]
    return {
        "start": eligible[block[0]][0],
        # Added in UTC: adding to a local time would follow the wall clock over a change of the clocks
        "end": (block[-1] + INTERVAL).astimezone(zone),
        "duration_minutes": len(block) * INTERVAL // timedelta(minutes=1),
        "price_min": min(prices),
        "price_max": max(prices),
        "price_mean": fmean(prices),
    }


def _days_of(period: Mapping[str, Any]) -> set[date]:
    """Return the days a block has quarter hours on."""
    return {period["start"].date(), (period["end"].astimezone(UTC) - INTERVAL).astimezone(period["end"].tzinfo).date()}
