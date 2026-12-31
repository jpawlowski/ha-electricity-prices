"""The inputs and the plan of a battery, and what a quarter hour in a state does to it."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from math import isfinite, sqrt


class State(StrEnum):
    """What a battery is told to do."""

    NORMAL = "normal"
    HOLD = "hold"
    CHARGE = "charge"
    FEED = "feed"


@dataclass(frozen=True, slots=True)
class Quarter:
    """What is known and expected of one quarter hour."""

    start: datetime
    buy_price: float
    sell_price: float | None = None
    consumption_kwh: float = 0.0
    sun_kwh: float = 0.0


@dataclass(frozen=True, slots=True)
class Battery:
    """A battery, its limits and what it is allowed to do."""

    capacity_kwh: float
    soc_percent: float
    charge_power_w: float
    discharge_power_w: float
    reserve_percent: float = 10.0
    target_percent: float = 100.0
    round_trip_efficiency: float = 0.75
    min_advantage: float = 0.0
    may_charge_from_grid: bool = False
    may_feed_in: bool = False

    def __post_init__(self) -> None:
        """
        Refuse what no battery can be; a state of charge outside 0 to 100 percent is taken as the nearest end.

        Raises:
            ValueError: With the fields that are out of range.

        """
        wrong = [
            name
            for name, fits in (
                ("capacity_kwh", self.capacity_kwh > 0),
                ("soc_percent", True),
                ("charge_power_w", self.charge_power_w >= 0),
                ("discharge_power_w", self.discharge_power_w >= 0),
                ("reserve_percent", 0 <= self.reserve_percent <= 100),
                ("target_percent", 0 <= self.target_percent <= 100),
                ("round_trip_efficiency", 0 < self.round_trip_efficiency <= 1),
                ("min_advantage", self.min_advantage >= 0),
            )
            if not (fits and isfinite(getattr(self, name)))
        ]
        if wrong:
            msg = f"Out of range for a battery: {', '.join(wrong)}"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class Step:
    """One quarter hour of a plan."""

    start: datetime
    end: datetime
    state: State
    soc_percent: float
    from_grid_kwh: float
    to_grid_kwh: float
    from_sun_kwh: float
    from_grid_to_battery_kwh: float
    from_battery_kwh: float


@dataclass(frozen=True, slots=True)
class Reason:
    """Why a state, as a code and the numbers behind it."""

    code: str
    numbers: Mapping[str, float]


@dataclass(frozen=True, slots=True)
class Change:
    """A step from which on the battery is in another state."""

    index: int
    state: State
    reason: Reason


@dataclass(frozen=True, slots=True)
class Plan:
    """The quarter hours ahead, why the state changes and what that saves."""

    steps: tuple[Step, ...]
    changes: tuple[Change, ...]
    saving: float


@dataclass(frozen=True, slots=True)
class Cell:
    """The battery in kWh, as the planner calculates with it."""

    capacity: float
    reserve: float
    target: float
    charge: float
    discharge: float
    one_way: float
    may_charge: bool
    may_feed: bool

    @classmethod
    def of(cls, battery: Battery) -> Cell:
        """Translate the limits of a battery; charge and discharge are what a quarter hour can move."""
        capacity = battery.capacity_kwh
        return cls(
            capacity=capacity,
            reserve=battery.reserve_percent / 100 * capacity,
            target=battery.target_percent / 100 * capacity,
            charge=battery.charge_power_w / 4000,
            discharge=battery.discharge_power_w / 4000,
            one_way=sqrt(battery.round_trip_efficiency),
            may_charge=battery.may_charge_from_grid,
            may_feed=battery.may_feed_in,
        )


def move(cell: Cell, state: State, stored: float, surplus: float, deficit: float, share: float) -> tuple[float, ...]:
    """
    Return what a quarter hour in a state does, from `stored` kWh in the battery.

    `surplus` is the sun left after the house, `deficit` what the house needs beyond the sun; `share` is how much of
    the quarter hour is ahead, which limits the power.

    Returns:
        The energy stored afterwards, taken from the grid, fed into the grid, taken by the battery from the sun and
        from the grid, and delivered by the battery.

    """
    charge, discharge = cell.charge * share, cell.discharge * share
    room = max(0.0, cell.capacity - stored) / cell.one_way
    from_sun = min(surplus, charge, room)
    from_grid = delivered = 0.0
    if state is State.CHARGE:
        wanted = max(0.0, cell.target - stored) / cell.one_way
        from_grid = max(0.0, min(charge - from_sun, wanted - from_sun))
    elif state is State.NORMAL or state is State.FEED:
        available = max(0.0, stored - cell.reserve) * cell.one_way
        if state is State.FEED:
            from_sun = 0.0
            delivered = min(discharge, available)
        else:
            delivered = min(deficit, discharge, available)
    after = stored + (from_sun + from_grid) * cell.one_way - delivered / cell.one_way
    balance = deficit - delivered - (surplus - from_sun)
    imported = max(0.0, balance) + from_grid
    exported = max(0.0, -balance)
    return after, imported, exported, from_sun, from_grid, delivered
