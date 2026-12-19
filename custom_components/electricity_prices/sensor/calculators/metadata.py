"""Calculator for what the price source knows about the home, and for the day patterns."""

from custom_components.electricity_prices.entity_utils.helpers import find_current_segment_in_data
from custom_components.electricity_prices.sensor.helpers import normalize_enum_state
from homeassistant.util.dt import parse_datetime

from .base import ElectricityPricesBaseCalculator


class ElectricityPricesMetadataCalculator(ElectricityPricesBaseCalculator):
    """
    Calculator for what the price source knows about the home, and for the day patterns.

    Handles sensors that expose static or slowly-changing user data from the
    price source, such as home characteristics, metering point information, and
    subscription details.
    """

    def get_home_detail(self, key: str) -> str | float | None:
        """Return a detail of the home, or None if the price source does not know it."""
        home = self.coordinator.home
        return home.details.get(key) if home else None

    def get_home_detail_option(self, key: str) -> str | None:
        """Return a detail with fixed options, in the lower case a sensor of device class ENUM needs."""
        return normalize_enum_state(self.get_home_detail(key))

    def get_day_pattern_value(self, day: str) -> str | None:
        """
        Get the detected price pattern for a calendar day.

        Args:
            day: One of "yesterday", "today", or "tomorrow".

        Returns:
            Pattern string (e.g. "valley", "peak", "flat") or None if not available.

        """
        if not self.coordinator.data:
            return None

        day_patterns = self.coordinator.data.get("dayPatterns")
        if not day_patterns:
            return None

        day_data = day_patterns.get(day)
        if not day_data:
            return None

        return day_data.get("pattern")

    def get_current_price_phase_value(self) -> str | None:
        """
        Get the current intra-day price phase (rising / falling / flat).

        Finds the monotone segment in today's day-pattern that covers the
        current time and returns its type string.

        Returns:
            "rising", "falling", or "flat", or None if data is unavailable.

        """
        current_index, segments = self._find_current_segment()
        if current_index is None or segments is None:
            return None
        return segments[current_index].get("type")

    def get_next_price_phase_value(self) -> str | None:
        """
        Get the next intra-day price phase (rising / falling / flat).

        Finds the monotone segment that starts after the current segment.
        If the current segment is the last of today, falls back to the first
        segment of tomorrow (if available).

        Returns:
            "rising", "falling", or "flat", or None if no next segment exists.

        """
        current_index, segments = self._find_current_segment()
        if current_index is None or segments is None:
            return None

        # Next segment in today
        if current_index + 1 < len(segments):
            return segments[current_index + 1].get("type")

        # Fall back to tomorrow's first segment
        if not self.coordinator.data:
            return None
        day_patterns = self.coordinator.data.get("dayPatterns")
        if not day_patterns:
            return None
        tomorrow_data = day_patterns.get("tomorrow")
        if not tomorrow_data:
            return None
        tomorrow_segments: list[dict] = tomorrow_data.get("segments", [])
        if not tomorrow_segments:
            return None
        return tomorrow_segments[0].get("type")

    def _find_current_segment(self) -> tuple[int, list[dict]] | tuple[None, None]:
        """Find the currently active segment in today's day pattern, or (None, None)."""
        if not self.coordinator.data:
            return None, None
        return find_current_segment_in_data(self.coordinator.data, time=self.coordinator.time)

    def get_price_phase_timing_value(self, value_type: str) -> object:
        """
        Get timing-related values for the current intra-day price phase segment.

        Args:
            value_type: One of "end_time", "remaining_minutes", "duration", "progress".

        Returns:
            - datetime for "end_time"
            - int/float for duration/remaining/progress (0 when no active segment)
            - None for timestamps when no segment is available

        """
        current_index, segments = self._find_current_segment()
        if current_index is None or segments is None:
            return 0 if value_type in ("remaining_minutes", "duration", "progress") else None

        seg = segments[current_index]
        time = self.coordinator.time

        if value_type == "end_time":
            end_str: str | None = seg.get("end")
            if not end_str:
                return None
            return parse_datetime(end_str)

        if value_type == "remaining_minutes":
            end_str = seg.get("end")
            if not end_str:
                return 0
            minutes = time.minutes_until_rounded(end_str)
            return max(0, minutes)

        if value_type == "duration":
            start_str: str | None = seg.get("start")
            end_str = seg.get("end")
            if not start_str or not end_str:
                return None
            start_dt = parse_datetime(start_str)
            end_dt = parse_datetime(end_str)
            if start_dt is None or end_dt is None:
                return None
            return max(0.0, (end_dt - start_dt).total_seconds() / 60)

        if value_type == "progress":
            start_str = seg.get("start")
            end_str = seg.get("end")
            if not start_str or not end_str:
                return 0
            start_dt = parse_datetime(start_str)
            end_dt = parse_datetime(end_str)
            if start_dt is None or end_dt is None:
                return 0
            now = time.now()
            total = (end_dt - start_dt).total_seconds()
            if total <= 0:
                return 0
            elapsed = (now - start_dt).total_seconds()
            return min(100.0, max(0.0, (elapsed / total) * 100))

        return None

    def get_next_phase_of_type_value(self, phase_type: str, value_type: str) -> object:
        """
        Find the next intra-day phase of a given type and return its timing.

        Searches remaining segments for today (after current) plus all of tomorrow.

        Args:
            phase_type: "rising", "falling", or "flat".
            value_type: "start_time" (returns datetime) or "in_minutes" (returns int).

        Returns:
            - datetime for "start_time"
            - int for "in_minutes"
            - None if no future segment of this type exists

        """
        if not self.coordinator.data:
            return None

        day_patterns = self.coordinator.data.get("dayPatterns")
        if not day_patterns:
            return None

        current_index, today_segments = self._find_current_segment()
        if today_segments is None:
            return None

        # Remaining segments in today (after current index)
        start_idx = (current_index + 1) if current_index is not None else 0
        remaining_today: list[dict] = today_segments[start_idx:]

        # All segments in tomorrow (if available)
        tomorrow_data = day_patterns.get("tomorrow")
        tomorrow_segments: list[dict] = tomorrow_data.get("segments", []) if tomorrow_data else []

        # Search in order: remaining today → all tomorrow
        for segment in (*remaining_today, *tomorrow_segments):
            if segment.get("type") == phase_type:
                start_str: str | None = segment.get("start")
                if not start_str:
                    continue
                if value_type == "start_time":
                    return parse_datetime(start_str)
                if value_type == "in_minutes":
                    return self.coordinator.time.minutes_until_rounded(start_str)

        return None
