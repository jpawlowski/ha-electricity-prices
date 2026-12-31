"""Pure utility functions for coordinator module."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, Literal

from .time_service import get_market_day_end

if TYPE_CHECKING:
    from .time_service import ElectricityPricesTimeService

_LOGGER = logging.getLogger(__name__)


def get_intervals_for_day_offsets(
    coordinator_data: dict[str, Any] | None,
    offsets: list[int],
    *,
    time: ElectricityPricesTimeService,
) -> list[dict[str, Any]]:
    """
    Get the intervals of the given day offsets from coordinator data.

    Args:
        coordinator_data: Coordinator data dict (typically coordinator.data).
        offsets: Day offsets relative to today, see `filter_intervals_by_day_offsets`.
        time: The caller's time service; its "now" decides which day is today.

    Returns:
        The matching intervals, in chronological order.

    Example:
        today = get_intervals_for_day_offsets(coordinator.data, [0], time=coordinator.time)

    """
    if not coordinator_data:
        return []
    return filter_intervals_by_day_offsets(coordinator_data.get("priceInfo", []), offsets, time=time)


def filter_intervals_by_day_offsets(
    intervals: Sequence[dict[str, Any]],
    offsets: list[int],
    *,
    time: ElectricityPricesTimeService,
) -> list[dict[str, Any]]:
    """
    Keep the intervals that fall on the given day offsets.

    "Today" is the date of `time.now()` in its own timezone: the home's, and
    shifted for a time-travel view.

    Args:
        intervals: Price intervals with a `startsAt` datetime or ISO string.
        offsets: Day offsets relative to today (e.g. [0, 1] for today and tomorrow).
                 Range: -374 to +1 (one year + one week back, tomorrow ahead);
                 offsets outside it are ignored.
        time: The caller's time service.

    Returns:
        The matching intervals, in chronological order.

    """
    if not intervals:
        return []

    now = time.now()
    target_dates = {now.date() + timedelta(days=offset) for offset in offsets if -374 <= offset <= 1}
    if not target_dates:
        return []

    zone = now.tzinfo
    result = []
    for interval in intervals:
        starts_at = interval.get("startsAt")
        if not isinstance(starts_at, datetime) and (starts_at := time.get_interval_time(interval)) is None:
            continue
        local = starts_at if starts_at.tzinfo is zone else starts_at.astimezone(zone)
        if local.date() in target_dates:
            result.append(interval)
    return result


def get_tomorrow_status(
    coordinator_data: dict[str, Any] | None,
    *,
    time: ElectricityPricesTimeService,
) -> Literal["none", "partial", "full"]:
    """
    Tell how much of tomorrow's prices the data holds.

    Tomorrow counts as available only when every interval is there that its auction
    decides, in the home's timezone, which may differ from Home Assistant's. That is
    the whole day (92, 96 or 100 quarter hours), or an hour less in Ireland and Portugal.
    "Today" is taken from `time`, so a time-travel view checks its own tomorrow.

    Args:
        coordinator_data: Coordinator data dict holding `priceInfo`.
        time: The coordinator's ElectricityPricesTimeService.

    Returns:
        "none" without a single interval of tomorrow, "full" with the whole day,
        "partial" in between.

    """
    return get_tomorrow_coverage(coordinator_data, time=time)[1]


def get_tomorrow_coverage(
    coordinator_data: dict[str, Any] | None,
    *,
    time: ElectricityPricesTimeService,
) -> tuple[int, Literal["none", "partial", "full"]]:
    """Count tomorrow's intervals and tell what share of the day they cover, as `get_tomorrow_status` does."""
    start, midnight = time.get_home_day_boundaries(1)
    end = get_market_day_end(midnight)
    count = sum(
        1
        for interval in (coordinator_data or {}).get("priceInfo") or []
        if (starts_at := time.get_interval_time(interval)) is not None and start <= starts_at < end
    )
    if not count:
        return 0, "none"
    expected = (end.astimezone(UTC) - start.astimezone(UTC)) // timedelta(minutes=15)
    return count, "full" if count >= expected else "partial"


def parse_all_timestamps(price_data: dict[str, Any], *, time: ElectricityPricesTimeService) -> dict[str, Any]:
    """
    Parse all API timestamp strings to datetime objects.

    This is the SINGLE place where we convert API strings to datetime objects.
    After this, all code works with datetime objects, not strings.

    Performance: ~200 timestamps parsed ONCE instead of multiple times per update cycle.

    Args:
        price_data: Raw API data with string timestamps (single-home structure)
        time: ElectricityPricesTimeService for parsing

    Returns:
        Same structure but with datetime objects instead of strings

    """
    if not price_data:
        return price_data

    # Single-home structure: price_info is a flat list of intervals
    price_info = price_data.get("price_info", [])

    # Skip if price_info is not a list (empty or invalid)
    if not isinstance(price_info, list):
        return price_data

    # Parse once, into the clock's timezone; a datetime from the cache may come from a clock
    # that did not know the home's timezone yet
    for interval in price_info:
        starts_at = interval.get("startsAt")
        if isinstance(starts_at, str) and starts_at:
            interval["startsAt"] = time.parse_and_localize(starts_at)
        elif isinstance(starts_at, datetime):
            interval["startsAt"] = time.as_local(starts_at)

    return price_data
