"""New amounts from a day on, as with another supplier or a new price sheet: what counted until then stays in the list."""

from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from .components import ElectricityPricesComponentKind


def get_entries_from(stored: Iterable[Mapping[str, Any]], day: date) -> list[dict[str, Any]]:
    """Return the stored components that count on a day or later, to start the new list with."""
    return [dict(entry) for entry in stored if not _ended_before(entry, day)]


def get_entries_after(stored: Iterable[Mapping[str, Any]], day: date) -> list[dict[str, Any]]:
    """Return the stored components that start only after a day, which the user may have forgotten."""
    return [dict(entry) for entry in stored if (start := entry.get("valid_from")) and date.fromisoformat(start) > day]


def change_from(
    stored: Iterable[Mapping[str, Any]], entered: Iterable[Mapping[str, Any]], day: date
) -> list[dict[str, Any]]:
    """
    Return the list with new components from a day on.

    Nothing changes before that day: what counted then ends on the day before. From it on, only the new ones count.

    Args:
        stored: The components so far.
        entered: All components from the day on, also those that start later. The ones of `get_entries_from()` that are
            still the same stay a single entry.
        day: The first day of the new ones.

    """
    stored = [dict(entry) for entry in stored]
    new = [dict(entry) for entry in entered]
    # One entry for both times could not keep the order for both
    unchanged = [] if _needs_order([*stored, *new]) else [entry for entry in stored if entry in new]

    result = []
    for entry in stored:
        if _ended_before(entry, day):
            result.append(entry)
        elif entry not in unchanged and entry.get("value") is not None and _starts_before(entry, day):
            result.append(entry | {"valid_to": (day - timedelta(days=1)).isoformat()})
    for entry in new:
        starts_earlier = entry not in unchanged and _starts_before(entry, day)
        result.append(entry | ({"valid_from": day.isoformat()} if starts_earlier else {}))
    return result


def put_ended_last(stored: Iterable[Mapping[str, Any]], today: date) -> list[dict[str, Any]]:
    """Return a list with what has ended at its end, unless a percentage of everything above it needs the order."""
    entries = [dict(entry) for entry in stored]
    return entries if _needs_order(entries) else sorted(entries, key=lambda entry: _ended_before(entry, today))


def _needs_order(entries: Iterable[Mapping[str, Any]]) -> bool:
    """Return whether one of the components is a percentage of everything above it."""
    return any(
        entry["kind"] == ElectricityPricesComponentKind.PERCENTAGE and not entry.get("base") for entry in entries
    )


def _starts_before(entry: Mapping[str, Any], day: date) -> bool:
    """Return whether a component counts before a day."""
    return not (start := entry.get("valid_from")) or date.fromisoformat(start) < day


def _ended_before(entry: Mapping[str, Any], day: date) -> bool:
    """Return whether a component does not count on a day or later."""
    return bool(end := entry.get("valid_to")) and date.fromisoformat(end) < day
