"""Timestamp index for O(1) interval lookups."""

from datetime import UTC, datetime
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)
_LOGGER_DETAILS = logging.getLogger(__name__ + ".details")


class ElectricityPricesIntervalPoolTimestampIndex:
    """
    Fast O(1) timestamp-based interval lookup.

    Maps the moment an interval starts to fetch group + interval indices. A moment, not the time on the wall: the night
    the clocks go back has 02:00 twice.

    Structure:
        {
            "2025-11-24T23:00:00": {
                "fetch_group_index": 0,   # Index in fetch groups list
                "interval_index": 2       # Index within that group's intervals
            },
            ...
        }

    Normalization:
        A timestamp is turned into its time in UTC, as 19 characters (YYYY-MM-DDTHH:MM:SS), which sort as the moments
        do. One without an offset is read as UTC.
    """

    def __init__(self) -> None:
        """Initialize empty timestamp index."""
        self._index: dict[str, dict[str, int]] = {}

    def add(
        self,
        interval: dict[str, Any],
        fetch_group_index: int,
        interval_index: int,
    ) -> None:
        """
        Add interval to index.

        Args:
            interval: Interval dict with "startsAt" ISO timestamp.
            fetch_group_index: Index of fetch group containing this interval.
            interval_index: Index within that fetch group's intervals list.

        """
        starts_at_normalized = self.normalize(interval["startsAt"])
        self._index[starts_at_normalized] = {
            "fetch_group_index": fetch_group_index,
            "interval_index": interval_index,
        }

    def get(self, timestamp: str) -> dict[str, int] | None:
        """
        Look up interval location by timestamp.

        Args:
            timestamp: ISO timestamp string (will be normalized).

        Returns:
            Dict with fetch_group_index and interval_index, or None if not found.

        """
        starts_at_normalized = self.normalize(timestamp)
        return self._index.get(starts_at_normalized)

    def contains(self, timestamp: str) -> bool:
        """
        Check if timestamp exists in index.

        Args:
            timestamp: ISO timestamp string (will be normalized).

        Returns:
            True if timestamp is in index.

        """
        starts_at_normalized = self.normalize(timestamp)
        return starts_at_normalized in self._index

    def remove(self, timestamp: str) -> None:
        """
        Remove timestamp from index.

        Args:
            timestamp: ISO timestamp string (will be normalized).

        """
        starts_at_normalized = self.normalize(timestamp)
        self._index.pop(starts_at_normalized, None)

    def clear(self) -> None:
        """Clear entire index."""
        self._index.clear()

    def rebuild(self, fetch_groups: list[dict[str, Any]]) -> None:
        """
        Rebuild index from fetch groups.

        Used after GC operations that modify fetch group structure.

        Args:
            fetch_groups: List of fetch group dicts.

        """
        self._index.clear()

        for fetch_group_idx, group in enumerate(fetch_groups):
            for interval_idx, interval in enumerate(group["intervals"]):
                starts_at_normalized = self.normalize(interval["startsAt"])
                self._index[starts_at_normalized] = {
                    "fetch_group_index": fetch_group_idx,
                    "interval_index": interval_idx,
                }

        _LOGGER_DETAILS.debug(
            "Rebuilt index: %d timestamps indexed",
            len(self._index),
        )

    def keys_in_range(self, start_timestamp: str, end_timestamp: str) -> list[str]:
        """
        Return the keys of the indexed intervals that start inside a range, in the order of time.

        Selecting what is actually indexed - rather than generating the timestamps a
        range is expected to contain and looking each one up - is what makes lookups
        independent of interval length. Ranges spanning the 2025-10-01 hourly to
        quarter-hourly switch, ranges whose bounds sit off the interval grid, and
        caches with gaps all work without the caller knowing the resolution.

        Args:
            start_timestamp: ISO timestamp string, inclusive.
            end_timestamp: ISO timestamp string, exclusive.

        Returns:
            Sorted list of keys within the range. Empty if none.

        """
        start_key = self.normalize(start_timestamp)
        end_key = self.normalize(end_timestamp)
        return sorted(key for key in self._index if start_key <= key < end_key)

    def get_raw_index(self) -> dict[str, dict[str, int]]:
        """Get raw index dict (for serialization)."""
        return self._index

    def count(self) -> int:
        """Count total indexed timestamps."""
        return len(self._index)

    @staticmethod
    def normalize(timestamp: str) -> str:
        """
        Return the key of the moment a timestamp names.

        Example:
            "2026-10-25T02:00:00+01:00" → "2026-10-25T01:00:00"

        """
        moment = datetime.fromisoformat(timestamp)
        if moment.tzinfo is not None:
            moment = moment.astimezone(UTC)
        return moment.strftime("%Y-%m-%dT%H:%M:%S")
