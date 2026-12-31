"""
What a run costs a house with its own sun.

The part of a run that the sun left over covers is not free: that energy would have been fed into the grid. So it costs
what feeding in would have paid, nothing where nobody pays, and less than nothing where feeding in costs money. The rest
comes from the grid at the price to pay. Energy is in kWh, money in the currency of the prices.

A battery is not part of this: it would keep what is left over for later, where it is mostly worth more.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .time import as_utc

if TYPE_CHECKING:
    from .household import Household


@dataclass(frozen=True, slots=True)
class RunCost:
    """What a run takes from where, and what that costs."""

    from_sun_kwh: float
    from_grid_kwh: float
    grid_cost: float
    missed_feed_in: float
    """What the energy from the sun would have brought in the grid."""

    @property
    def cost(self) -> float:
        """Return what the run costs altogether."""
        return self.grid_cost + self.missed_feed_in

    def __add__(self, other: RunCost) -> RunCost:
        """Return both together."""
        return RunCost(
            self.from_sun_kwh + other.from_sun_kwh,
            self.from_grid_kwh + other.from_grid_kwh,
            self.grid_cost + other.grid_cost,
            self.missed_feed_in + other.missed_feed_in,
        )


@dataclass(frozen=True, slots=True)
class RunWithSun:
    """A run, and the sun left over that it can use."""

    surplus: Mapping[datetime, float]
    """What the sun is expected to leave over in each quarter hour, by its start in UTC. A missing one has none."""
    energy_kwh: float | None = None
    """The energy of the run, spread evenly over its quarter hours."""
    power_profile: Sequence[int] | None = None
    """The power in W in each quarter hour of the run instead."""

    def evenly(self) -> RunWithSun:
        """Return the same run at its mean power, for quarter hours whose place in the run is not known yet."""
        if not self.power_profile:
            return self
        return replace(self, energy_kwh=sum(self.power_profile) / 4000, power_profile=None)

    def loads(self, count: int) -> list[float]:
        """Return the energy of each quarter hour, if the run takes that many."""
        if self.power_profile:
            return [watts / 4000 for watts in self.power_profile[:count]]
        return [(self.energy_kwh or 0.0) / count] * count

    def cost_of(self, interval: Mapping[str, Any], load: float) -> RunCost:
        """Return what one quarter hour of the run costs in this price interval."""
        start = interval["startsAt"]
        moment = as_utc(start if isinstance(start, datetime) else datetime.fromisoformat(start))
        from_sun = min(load, self.surplus.get(moment, 0.0))
        from_grid = load - from_sun
        return RunCost(from_sun, from_grid, from_grid * interval["total"], from_sun * (interval.get("feed_in") or 0.0))

    def cost(self, intervals: Sequence[Mapping[str, Any]]) -> RunCost:
        """Return what the whole run costs in these price intervals."""
        total = RunCost(0.0, 0.0, 0.0, 0.0)
        for interval, load in zip(intervals, self.loads(len(intervals)), strict=True):
            total += self.cost_of(interval, load)
        return total

    def priced(self, intervals: Sequence[dict[str, Any]], count: int) -> list[dict[str, Any]]:
        """Return the intervals with what a kWh of the evenly spread run costs in them as their price."""
        load = self.evenly().loads(count)[0]
        result = []
        for interval in intervals:
            cost = self.cost_of(interval, load)
            # Without any sun the price itself, so that equal prices stay equal
            result.append({**interval, "total": cost.cost / load} if cost.from_sun_kwh else interval)
        return result


def surplus_of(household: Household) -> dict[datetime, float]:
    """Return what the sun is expected to leave over after the house, by quarter hour."""
    return {
        start: max(0.0, sun - consumed)
        for start, sun, consumed in zip(household.starts, household.sun.kwh, household.consumption.kwh, strict=True)
    }
