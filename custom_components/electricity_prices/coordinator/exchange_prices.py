"""Turns the exchange prices in the interval pool into the prices and levels of a home."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.level import calculate_levels

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import tzinfo

    from custom_components.electricity_prices.logic.price.formula import ElectricityPricesFormula


def complete_exchange_prices(
    intervals: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]],
    formula: ElectricityPricesFormula,
    zone: tzinfo,
) -> list[dict[str, Any]]:
    """
    Return the intervals with the price to pay as `total`, its components and its level.

    The exchange price stays in `energy`, and everything is worked out from it, so completed intervals can be completed
    again after a setting changed.

    Args:
        intervals: Intervals in the form of the pool, sorted by start.
        history: The intervals before them that the levels compare with; those in both count once.
        formula: The price components of the home.
        zone: The time zone of the home, in which the windows of the formula are given.

    """
    completed: dict[datetime, dict[str, Any]] = {}
    wanted: list[datetime] = []
    for group, is_wanted in ((history, False), (intervals, True)):
        for interval in group:
            starts_at = interval["startsAt"]
            moment = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
            spot = interval["energy"]
            total = formula.total(spot, moment.astimezone(zone))
            start = moment.astimezone(UTC)
            completed[start] = {**interval, "total": total, "tax": round(total - spot, 6)}
            if is_wanted:
                wanted.append(start)

    starts = sorted(completed)
    levels = calculate_levels([(start, completed[start]["total"]) for start in starts])
    for start, level in zip(starts, levels, strict=True):
        completed[start].pop("level", None)
        if level is not None:
            completed[start]["level"] = level
    return [completed[start] for start in wanted]
