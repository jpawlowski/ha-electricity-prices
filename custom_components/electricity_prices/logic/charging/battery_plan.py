"""
Plan a small home battery that covers the consumption of a house and may charge from the grid once.

Two things are planned from the prices of the quarter hours ahead: how dear each of them is, as a band, and the one
block of charging that saves most. What the battery does at a given moment is decided elsewhere from its state of charge.

Money is in the currency of the prices, energy in kWh. Losses of the round trip are split evenly between charging and
discharging. Energy below the reserve is never used and therefore worth nothing.
"""

from bisect import bisect_right, insort
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate
from math import ceil, sqrt

BANDS = "0123456789abcdefghijklmnopqrstuvwxyz"
# Marks a quarter hour before the charging block that is too cheap to use stored energy in and buy it back.
TOO_CHEAP = "-"
_MINIMUM_CHARGING_QUARTERS = 2
_EPSILON = 1e-9


@dataclass(frozen=True)
class BalconyBattery:
    """The battery, the house it feeds and what a kWh has to gain."""

    capacity_kwh: float
    reserve_percent: float
    target_percent: float
    charge_power_w: float
    consumption_w: float
    round_trip_efficiency: float
    min_advantage: float = 0.0


@dataclass(frozen=True)
class ChargingBlock:
    """Charging from the grid at full power, in quarter hours from the start of the prices."""

    first: int
    quarters: int
    energy_kwh: float
    cost: float
    saving: float
    buy_back_price: float


@dataclass(frozen=True)
class BalconyPlan:
    """The band of each quarter hour, and the charging block or why there is none."""

    bands: str
    block: ChargingBlock | None
    reason: str | None


class _Dearest:
    """What an amount of energy is worth when it covers the dearest of some quarter hours first."""

    def __init__(self, ascending: Sequence[tuple[float, float]]) -> None:
        """Take the price and the demand of each quarter hour, ordered by price."""
        self.prices = tuple(price for price, _ in ascending)
        self.dearest = self.prices[::-1]
        ordered = ascending[::-1]
        self.energy = (0.0, *accumulate(demand for _, demand in ordered))
        self.sums = (0.0, *accumulate(price * demand for price, demand in ordered))

    @property
    def demand(self) -> float:
        """Return what these quarter hours can take."""
        return self.energy[-1]

    def demand_dearer_than(self, price: float) -> float:
        """Return what those that cost more than `price` can take."""
        return self.energy[len(self.prices) - bisect_right(self.prices, price)]

    def worth(self, energy: float) -> float:
        """Return what `energy` kWh save; a quarter hour that is used only in part counts that far."""
        energy = min(energy, self.demand)
        whole = bisect_right(self.energy, energy) - 1
        worth = self.sums[whole]
        if whole < len(self.dearest):
            worth += (energy - self.energy[whole]) * self.dearest[whole]
        return worth


def _suffixes_and_prefixes(prices: Sequence[float], demands: Sequence[float]) -> tuple[list[_Dearest], list[_Dearest]]:
    """Return for every position the quarter hours from it on, and those before it."""
    quarters = list(zip(prices, demands, strict=True))
    ascending: list[tuple[float, float]] = []
    before = [_Dearest(ascending)]
    for quarter in quarters:
        insort(ascending, quarter)
        before.append(_Dearest(ascending))
    ascending = []
    after = [_Dearest(ascending)]
    for quarter in reversed(quarters):
        insort(ascending, quarter)
        after.append(_Dearest(ascending))
    after.reverse()
    return after, before


def best_block(
    prices: Sequence[float],
    battery: BalconyBattery,
    soc_percent: float,
    *,
    first: int = 0,
    before_start: int | None = None,
    running_share: float = 1.0,
) -> tuple[ChargingBlock | None, str | None]:
    """
    Return the block of charging that saves most, or the reason why there is none.

    A block is measured against doing without it: the energy in the battery covers the dearest quarter hours of all.
    With it, stored energy is used before the block only where the price is above what buying it back costs, which
    leaves the battery as empty at the start of the block as the use before it makes it. Of the first quarter hour only
    `running_share` is still ahead. The block is chosen by what it saves less the minimum advantage of each kWh it adds;
    what it saves is reported without that.
    """
    if len(prices) - first < _MINIMUM_CHARGING_QUARTERS:
        return None, "no_time_left"
    efficiency = battery.round_trip_efficiency
    one_way = sqrt(efficiency)
    per_quarter = battery.consumption_w / 4000.0
    full_power = battery.charge_power_w / 4000.0
    stored = soc_percent / 100.0 * battery.capacity_kwh
    reserve = battery.reserve_percent / 100.0 * battery.capacity_kwh
    target = battery.target_percent / 100.0 * battery.capacity_kwh
    usable = max(0.0, stored - reserve) * one_way
    minimum = _MINIMUM_CHARGING_QUARTERS * full_power

    demands = [per_quarter * running_share] + [per_quarter] * (len(prices) - 1)
    after, before = _suffixes_and_prefixes(prices, demands)
    without = after[0].worth(usable)
    sums = (0.0, *accumulate(prices))
    longest = ceil(max(0.0, target - min(stored, reserve)) / one_way / full_power - _EPSILON)

    best: ChargingBlock | None = None
    best_gain = 0.0
    could_charge = False
    for start in range(first, len(prices) if before_start is None else min(before_start, len(prices))):
        earlier = before[start]
        for quarters in range(1, min(longest, len(prices) - start) + 1):
            end = start + quarters
            buy_back = (sums[end] - sums[start]) / quarters / efficiency + battery.min_advantage
            used_before = min(usable, earlier.demand_dearer_than(buy_back))
            at_start = stored - used_before / one_way
            bought = min(quarters * full_power, max(0.0, target - at_start) / one_way)
            whole = (quarters - 1) * full_power
            if bought <= whole + _EPSILON:
                continue  # A shorter block buys the same.
            if bought < minimum - _EPSILON:
                continue
            could_charge = True
            cost = (sums[end - 1] - sums[start]) * full_power + prices[end - 1] * (bought - whole)
            later = after[end]
            left = usable - used_before
            available = max(0.0, at_start + bought * one_way - reserve) * one_way
            added = max(0.0, min(available, later.demand) - min(left, later.demand))
            saving = earlier.worth(used_before) + later.worth(available) - cost - without
            gain = saving - battery.min_advantage * added
            if gain > best_gain + _EPSILON:
                best, best_gain = ChargingBlock(start, quarters, bought, cost, saving, buy_back), gain
    if best:
        return best, None
    return None, "not_worth_it" if could_charge else "battery_full"


def price_bands(prices: Sequence[float], min_advantage: float, block: ChargingBlock | None = None) -> str:
    """
    Return one character per quarter hour that sorts as the prices do.

    A band is as wide as the minimum advantage, so that what lies closer together counts as equally dear.
    """
    if not prices:
        return ""
    low = min(prices)
    width = max(min_advantage, (max(prices) - low) / (len(BANDS) - 1), 0.0001)
    return "".join(
        TOO_CHEAP
        if block and index < block.first and price <= block.buy_back_price
        else BANDS[min(len(BANDS) - 1, int((price - low) / width))]
        for index, price in enumerate(prices)
    )


def plan_balcony_battery(
    prices: Sequence[float],
    battery: BalconyBattery,
    *,
    soc_percent: float | None = None,
    may_charge: bool = False,
    first: int = 0,
    next_day: int | None = None,
    running_share: float = 1.0,
) -> BalconyPlan:
    """
    Return the bands of the quarter hours and, if charging is allowed, the block that saves most.

    With a block a day, one of today comes first where the best one starts at `next_day` or later and today's pays on
    its own, for the quarter hours until then.
    """
    block, reason = None, "charging_not_allowed"
    if may_charge and soc_percent is not None:
        block, reason = best_block(prices, battery, soc_percent, first=first, running_share=running_share)
        if block and next_day is not None and block.first >= next_day:
            sooner, _ = best_block(
                prices[: block.first],
                battery,
                soc_percent,
                first=first,
                before_start=next_day,
                running_share=running_share,
            )
            block = sooner or block
    return BalconyPlan(price_bands(prices, battery.min_advantage, block), block, reason)
