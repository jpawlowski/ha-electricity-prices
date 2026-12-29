"""Adds to the prices in the interval pool what their source does not deliver: price components and levels."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.level import calculate_levels

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import tzinfo

    from custom_components.electricity_prices.logic.price.formula import ElectricityPricesFormula


def complete_prices(
    intervals: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]],
    formula: ElectricityPricesFormula | None,
    zone: tzinfo,
) -> list[dict[str, Any]]:
    """
    Return the intervals with their level and, for exchange prices, the price to pay as `total` and its components.

    An exchange price stays in `energy`, and everything is worked out from it, so completed intervals can be completed
    again after a setting changed.

    Args:
        intervals: Intervals in the form of the pool, sorted by start.
        history: The intervals before them that the levels compare with; those in both count once.
        formula: The price components of the home, or None where the source delivers the price to pay.
        zone: The time zone of the home, in which the windows of the formula are given.

    """
    completed: dict[datetime, dict[str, Any]] = {}
    wanted: list[datetime] = []
    for group, is_wanted in ((history, False), (intervals, True)):
        for interval in group:
            starts_at = interval["startsAt"]
            moment = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
            start = moment.astimezone(UTC)
            completed[start] = dict(interval)
            if formula is not None:
                spot = interval["energy"]
                total = formula.total(spot, moment.astimezone(zone))
                completed[start] |= {"total": total, "tax": round(total - spot, 6)}
            if is_wanted:
                wanted.append(start)

    starts = sorted(completed)
    levels = calculate_levels([(start, completed[start]["total"]) for start in starts])
    for start, level in zip(starts, levels, strict=True):
        completed[start].pop("level", None)
        if level is not None:
            completed[start]["level"] = level
    return [completed[start] for start in wanted]
