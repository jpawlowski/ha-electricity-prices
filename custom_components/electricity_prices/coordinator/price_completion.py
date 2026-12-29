"""Adds to the prices in the interval pool what their source does not deliver: price components and levels."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.level import calculate_levels

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import tzinfo

    from custom_components.electricity_prices.logic.price.components import ElectricityPricesPriceModel


SOURCE_KEYS = ("total", "tax", "level")
"""What the price components change in an interval."""


def complete_prices(
    intervals: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]],
    model: ElectricityPricesPriceModel,
    zone: tzinfo,
    *,
    has_exchange_price: bool,
    states_levels: bool,
) -> list[dict[str, Any]]:
    """
    Return the intervals with the price to pay as `total` and with their level.

    What the source said stays in `source`, and everything is worked out from it, so completed intervals can be completed
    again after a setting changed.

    Args:
        intervals: Intervals in the form of the pool, sorted by start.
        history: The intervals before them that the levels compare with; those in both count once.
        model: How the price to pay follows from the one of the source.
        zone: The time zone of the home, in which the times of the components are given.
        has_exchange_price: Whether `energy` is the price at the exchange.
        states_levels: Whether the source states levels. They hold for its own price only.

    """
    completed: dict[datetime, dict[str, Any]] = {}
    wanted: list[datetime] = []
    changes_price = model.changes_price
    for group, is_wanted in ((history, False), (intervals, True)):
        for interval in group:
            starts_at = interval["startsAt"]
            moment = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
            start = moment.astimezone(UTC)
            source = interval.get("source") or {key: interval[key] for key in SOURCE_KEYS if key in interval}
            result = {key: value for key, value in interval.items() if key not in {*SOURCE_KEYS, "source"}} | source
            completed[start] = result
            if changes_price:
                energy = interval.get("energy")
                total = model.price(moment.astimezone(zone), source["total"], energy if has_exchange_price else None)
                result |= {"total": total, "source": source}
                if energy is not None:
                    result["tax"] = round(total - energy, 6)
            if is_wanted:
                wanted.append(start)

    if states_levels and not changes_price:
        return [completed[start] for start in wanted]
    starts = sorted(completed)
    levels = calculate_levels([(start, completed[start]["total"]) for start in starts])
    for start, level in zip(starts, levels, strict=True):
        completed[start].pop("level", None)
        if level is not None:
            completed[start]["level"] = level
    return [completed[start] for start in wanted]
