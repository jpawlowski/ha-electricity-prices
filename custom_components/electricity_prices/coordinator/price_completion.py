"""Adds to the prices in the interval pool what their source does not deliver: price components and levels."""

from collections import defaultdict
from datetime import UTC, datetime
from statistics import fmean
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.logic.price.level import calculate_levels
from custom_components.electricity_prices.utils.average import clock_hour_key

from .interval_pool.conversion import RESOLUTION_CHANGE_DATETIME

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import tzinfo

    from custom_components.electricity_prices.logic.price.components import (
        ElectricityPricesFeedInModel,
        ElectricityPricesPriceModel,
    )


SOURCE_KEYS = ("total", "energy", "tax", "level")
"""What the price components and hourly billing change in an interval."""

AVERAGED_KEYS = ("total", "energy", "tax")
QUARTERS_PER_HOUR = 4


def average_hours(prices: Mapping[datetime, Mapping[str, Any]]) -> dict[datetime, dict[str, float]]:
    """
    Return the mean prices of each clock hour, by its start in UTC.

    An hour that lacks a quarter is left out: its mean would look right and be wrong.

    Args:
        prices: What the source said about each interval, by its start.

    """
    hours: dict[datetime, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for start, price in prices.items():
        for key in AVERAGED_KEYS:
            if (value := price.get(key)) is not None:
                hours[clock_hour_key(start)][key].append(value)
    result = {}
    for hour, values in hours.items():
        known = len(values["total"])
        if known == _intervals_of(hour, known):
            result[hour] = {key: round(fmean(each), 6) for key, each in values.items() if len(each) == known}
    return result


def _intervals_of(hour: datetime, known: int) -> int:
    """Return how many intervals make up a clock hour: one where prices were hourly, which the pool keeps as it is."""
    return 1 if hour < RESOLUTION_CHANGE_DATETIME and known == 1 else QUARTERS_PER_HOUR


def complete_prices(
    intervals: Iterable[Mapping[str, Any]],
    history: Iterable[Mapping[str, Any]],
    model: ElectricityPricesPriceModel,
    zone: tzinfo,
    *,
    feed_in: ElectricityPricesFeedInModel | None = None,
    has_exchange_price: bool,
    states_levels: bool,
    hourly: bool = False,
) -> list[dict[str, Any]]:
    """
    Return the intervals with the price to pay as `total`, their level and, if there is one, the feed-in price.

    What the source said stays in `source`, and everything is worked out from it, so completed intervals can be completed
    again after a setting changed.

    Args:
        intervals: Intervals in the form of the pool, sorted by start.
        history: The intervals before them that the levels compare with; those in both count once.
        model: How the price to pay follows from the one of the source.
        zone: The time zone of the home, in which the times of the components are given.
        feed_in: What the household gets for feeding into the grid, or None if it does not.
        has_exchange_price: Whether `energy` is the price at the exchange.
        states_levels: Whether the source states levels. They hold for its own price only.
        hourly: Whether each quarter hour costs the mean of its clock hour. The components come on top of the mean, so
            they can still change within the hour. An hour that is not whole in both groups together is left out.

    """
    given: dict[datetime, tuple[datetime, Mapping[str, Any]]] = {}
    wanted: list[datetime] = []
    for group, is_wanted in ((history, False), (intervals, True)):
        for interval in group:
            starts_at = interval["startsAt"]
            moment = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
            start = moment.astimezone(UTC)
            given[start] = moment, interval
            if is_wanted:
                wanted.append(start)
    sources = {
        start: interval.get("source") or {key: interval[key] for key in SOURCE_KEYS if key in interval}
        for start, (_, interval) in given.items()
    }
    means = average_hours(sources) if hourly or (feed_in is not None and feed_in.hourly) else {}

    completed: dict[datetime, dict[str, Any]] = {}
    changes_price = model.changes_price or hourly
    for start, (moment, interval) in given.items():
        source = sources[start]
        mean = means.get(clock_hour_key(start))
        if hourly and mean is None:
            continue
        base = (
            {key: value for key, value in source.items() if key not in AVERAGED_KEYS} | mean
            if hourly and mean
            else source
        )
        result = {
            key: value for key, value in interval.items() if key not in {*SOURCE_KEYS, "source", "feed_in"}
        } | base
        completed[start] = result
        local = moment.astimezone(zone)
        if feed_in is not None:
            paid_for = mean if feed_in.hourly else source
            exchange_price = paid_for.get("energy") if has_exchange_price and paid_for else None
            if paid_for is not None and (paid := feed_in.price(local, exchange_price)) is not None:
                result["feed_in"] = paid
        if changes_price:
            energy = base.get("energy")
            total = model.price(local, base["total"], energy if has_exchange_price else None)
            result |= {"total": total, "source": source}
            if energy is not None:
                result["tax"] = round(total - energy, 6)

    if states_levels and not changes_price:
        return [completed[start] for start in wanted if start in completed]
    starts = sorted(completed)
    levels = calculate_levels([(start, completed[start]["total"]) for start in starts])
    for start, level in zip(starts, levels, strict=True):
        completed[start].pop("level", None)
        if level is not None:
            completed[start]["level"] = level
    return [completed[start] for start in wanted if start in completed]
