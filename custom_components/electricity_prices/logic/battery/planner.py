"""
Find the states that cost least, by dynamic programming over the energy stored and the quarter hours.

From the last quarter hour backwards, the planner works out for levels of stored energy what the rest costs at best.
What lies between two levels is taken as the line between them. From the energy stored now it then goes forwards and
takes in each quarter hour the state that costs least together with the rest, calculating the battery exactly.

The costs are the money for the grid, less that for feeding in, plus the minimum advantage for each kWh taken out of
the battery and a little for each change of state, so that a state only changes where that gains something. A state,
once taken, lasts at least two quarter hours. Charging from the grid and feeding in last no longer than energy moves
that way, also where that is shorter.

The energy left at the end counts with what it is likely to spare later, cautiously: at the cheapest of the known
prices, and no more of it than the house takes out of the battery in a day like the known ones.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, timedelta
from typing import NamedTuple

from .model import Battery, Cell, Plan, Quarter, State, Step, move
from .reasons import changes_of

# Levels of stored energy the rest is worked out for, from empty to full
LEVELS = 160
MINIMUM_QUARTERS = 2
# A change of state has to gain this share of the mean price of a kWh
CHANGE_SHARE = 0.02
# Energy left at the end is worth a little less than the cheapest price, so that among equal prices it is used
KEPT_CAUTION = 0.95
_QUARTERS_A_DAY = 96
_STATES = (State.NORMAL, State.HOLD, State.CHARGE, State.FEED)
_NOTHING = 1e-9
_NEVER = float("inf")


class _Ahead(NamedTuple):
    """What one quarter hour brings: prices and what the house and the sun leave over."""

    buy: float
    sell: float | None
    surplus: float
    deficit: float
    share: float


class _Costs(NamedTuple):
    """What the plan is chosen by beyond the money."""

    wear: float
    change: float
    # What a kWh stored above the reserve is worth at the end, and for how many of them that holds
    kept: float
    usable: float


def plan_battery(
    quarters: Sequence[Quarter],
    battery: Battery,
    *,
    running_share: float = 1.0,
    current_state: State | None = None,
    quarters_in_state: int = MINIMUM_QUARTERS,
    change_share: float = CHANGE_SHARE,
) -> Plan:
    """
    Return the plan for the quarter hours, of which the first is the running one.

    Args:
        quarters: Without a gap, up to the end of the known prices.
        battery: The battery and the energy in it now.
        running_share: How much of the first quarter hour is ahead.
        current_state: The state the battery is in, if it is in one.
        quarters_in_state: For how many quarter hours it has been in it.
        change_share: What a change of state has to gain, as a share of the mean price of a kWh.

    Without any consumption among the quarter hours nothing is known of the house, and nothing is bought for it.

    Raises:
        ValueError: If there is no quarter hour.

    """
    if not quarters:
        msg = "A plan needs a quarter hour"
        raise ValueError(msg)
    unknown = not any(quarter.consumption_kwh > 0 for quarter in quarters)
    cell = Cell.of(battery)
    if unknown:
        cell = replace(cell, may_charge=False)
    ahead = [_ahead(quarter, running_share if index == 0 else 1.0) for index, quarter in enumerate(quarters)]
    costs = _costs(quarters, battery, cell, change_share)
    stored = min(100.0, max(0.0, battery.soc_percent)) / 100 * cell.capacity
    begun = (current_state, min(max(1, quarters_in_state), MINIMUM_QUARTERS)) if current_state else None

    rest = _rest_costs(ahead, cell, costs)
    states = _go_forwards(ahead, cell, costs, rest, stored, begun)
    normal = [State.NORMAL] * len(ahead)
    simplest = list(normal)
    if begun:
        energy = stored
        for index, quarter in enumerate(ahead[: MINIMUM_QUARTERS - begun[1]]):
            if begun[0] not in _offered(cell, quarter):
                break
            energy, _, does = _try(cell, costs, quarter, begun[0], energy)
            if not does:
                break
            simplest[index] = begun[0]
    # The lines between the levels are not exact, so make sure of the simplest plan
    if _total(simplest, ahead, cell, costs, stored, begun) <= _total(states, ahead, cell, costs, stored, begun):
        states = simplest

    flows = list(_walk(states, ahead, cell, stored))
    steps = tuple(
        Step(
            start=quarter.start,
            end=(quarter.start.astimezone(UTC) + timedelta(minutes=15)).astimezone(quarter.start.tzinfo),
            state=state,
            soc_percent=after / cell.capacity * 100,
            from_grid_kwh=imported,
            to_grid_kwh=exported,
            from_sun_kwh=from_sun,
            from_grid_to_battery_kwh=from_grid,
            from_battery_kwh=delivered,
        )
        for quarter, state, (after, imported, exported, from_sun, from_grid, delivered) in zip(
            quarters, states, flows, strict=True
        )
    )
    saving = _money(normal, ahead, cell, costs, stored) - _money(states, ahead, cell, costs, stored)
    blind = unknown and battery.may_charge_from_grid
    return Plan(steps=steps, changes=changes_of(quarters, steps, cell, battery, blind=blind), saving=saving)


def _costs(quarters: Sequence[Quarter], battery: Battery, cell: Cell, change_share: float) -> _Costs:
    """Return what a plan for these quarter hours is chosen by beyond the money."""
    prices = [quarter.buy_price for quarter in quarters]
    # What the house takes out of the battery in a day; without knowing the house, there is no such limit
    usable = cell.capacity
    if any(quarter.consumption_kwh > 0 for quarter in quarters):
        taken = sum(min(max(0.0, q.consumption_kwh - q.sun_kwh), cell.discharge) for q in quarters)
        usable = min(usable, taken / len(quarters) * _QUARTERS_A_DAY / cell.one_way)
    return _Costs(
        wear=battery.min_advantage,
        change=change_share * sum(map(abs, prices)) / len(prices),
        kept=max(0.0, min(prices) - battery.min_advantage) * cell.one_way * KEPT_CAUTION,
        usable=usable,
    )


def _left(stored: float, cell: Cell, costs: _Costs) -> float:
    """Return what the energy stored at the end is worth."""
    return min(max(0.0, stored - cell.reserve), costs.usable) * costs.kept


def _ahead(quarter: Quarter, share: float) -> _Ahead:
    """Net the sun with the house, within the quarter hour."""
    net = (quarter.sun_kwh - quarter.consumption_kwh) * share
    return _Ahead(quarter.buy_price, quarter.sell_price, max(0.0, net), max(0.0, -net), share)


def _offered(cell: Cell, quarter: _Ahead) -> list[State]:
    """Return the states the permissions and prices allow in a quarter hour."""
    return [
        state
        for state in _STATES
        if (state is not State.CHARGE or cell.may_charge)
        and (state is not State.FEED or (cell.may_feed and quarter.sell is not None))
    ]


def _try(cell: Cell, costs: _Costs, quarter: _Ahead, state: State, stored: float) -> tuple[float, float, bool]:
    """Return the energy stored afterwards, the cost, and whether the state does what its name says."""
    after, imported, exported, _, from_grid, delivered = move(
        cell, state, stored, quarter.surplus, quarter.deficit, quarter.share
    )
    cost = imported * quarter.buy - exported * (quarter.sell or 0.0) + delivered * costs.wear
    if state is State.CHARGE:
        return after, cost, from_grid > _NOTHING
    if state is State.FEED:
        # More goes to the grid than would anyway: out of the battery, or sun that it would have taken in
        held = move(cell, State.HOLD, stored, quarter.surplus, quarter.deficit, quarter.share)[2]
        return after, cost, exported > held + _NOTHING
    return after, cost, True


def _rest_costs(ahead: list[_Ahead], cell: Cell, costs: _Costs) -> list[dict[State, list[list[float]]]]:
    """
    Return for every quarter hour, state taken before it and its age what the rest costs at least, by level.

    `rest[index][state][age - 1][level]` holds for the quarter hours from `index` on.
    """
    step = cell.capacity / LEVELS
    levels = [level * step for level in range(LEVELS + 1)]
    worth = [-_left(stored, cell, costs) for stored in levels]
    end = {state: [worth] * MINIMUM_QUARTERS for state in _STATES}
    rest = [end]
    for quarter in reversed(ahead):
        following = rest[-1]
        offered = _offered(cell, quarter)
        table = {state: [[0.0] * (LEVELS + 1) for _ in range(MINIMUM_QUARTERS)] for state in _STATES}
        for level, stored in enumerate(levels):
            tried = []
            for state in offered:
                after, cost, does = _try(cell, costs, quarter, state, stored)
                if not does:
                    continue
                place = min(after / step, LEVELS - _NOTHING) if after > 0 else 0.0
                low = int(place)
                part = place - low
                values = [cost + ages[low] + (ages[low + 1] - ages[low]) * part for ages in following[state]]
                tried.append((state, values))
            # The best state to change to
            changed = min(values[0] for _, values in tried) + costs.change
            for previous in _STATES:
                going_on = next((values for state, values in tried if state is previous), None)
                for age in range(1, MINIMUM_QUARTERS + 1):
                    best = going_on[min(age + 1, MINIMUM_QUARTERS) - 1] if going_on else _NEVER
                    if (age == MINIMUM_QUARTERS or not going_on) and changed < best:
                        best = changed
                    table[previous][age - 1][level] = best
        rest.append(table)
    rest.reverse()
    return rest


def _go_forwards(
    ahead: list[_Ahead],
    cell: Cell,
    costs: _Costs,
    rest: list[dict[State, list[list[float]]]],
    stored: float,
    begun: tuple[State, int] | None,
) -> list[State]:
    """Take in each quarter hour the state that costs least together with the rest."""
    step = cell.capacity / LEVELS
    states: list[State] = []
    previous, age = begun or (None, MINIMUM_QUARTERS)
    for index, quarter in enumerate(ahead):
        offered = _offered(cell, quarter)
        forced = (
            previous is not None
            and previous in offered
            and age < MINIMUM_QUARTERS
            and _try(cell, costs, quarter, previous, stored)[2]
        )
        best: tuple[float, State, float, int] | None = None
        for state in [previous] if forced and previous else offered:
            after, cost, does = _try(cell, costs, quarter, state, stored)
            changes = previous is not None and state is not previous
            if not does:
                continue
            aged = min(age + 1, MINIMUM_QUARTERS) if state is previous else 1
            place = min(max(after / step, 0.0), LEVELS - _NOTHING)
            low = int(place)
            values = rest[index + 1][state][aged - 1]
            total = cost + values[low] + (values[low + 1] - values[low]) * (place - low)
            total += costs.change if changes else 0.0
            # Of equals the first, which is the simplest: changing to it has been paid for already
            if best is None or total < best[0] - _NOTHING:
                best = total, state, after, aged
        assert best is not None
        _, previous, stored, age = best
        states.append(previous)
    return states


def _walk(states: list[State], ahead: list[_Ahead], cell: Cell, stored: float):
    """Yield what each quarter hour does in these states."""
    for state, quarter in zip(states, ahead, strict=True):
        result = move(cell, state, stored, quarter.surplus, quarter.deficit, quarter.share)
        stored = result[0]
        yield result


def _money(states: list[State], ahead: list[_Ahead], cell: Cell, costs: _Costs, stored: float) -> float:
    """Return what the grid costs in these states, less the value of the energy left."""
    flows = list(_walk(states, ahead, cell, stored))
    total = sum(
        imported * quarter.buy - exported * (quarter.sell or 0.0)
        for quarter, (_, imported, exported, *_) in zip(ahead, flows, strict=True)
    )
    return total - _left(flows[-1][0], cell, costs)


def _total(
    states: list[State],
    ahead: list[_Ahead],
    cell: Cell,
    costs: _Costs,
    stored: float,
    begun: tuple[State, int] | None,
) -> float:
    """Return what the plan is chosen by: the money, the wear and the changes of state."""
    previous = begun[0] if begun else None
    total = _money(states, ahead, cell, costs, stored)
    for state, (*_, delivered) in zip(states, _walk(states, ahead, cell, stored), strict=True):
        total += delivered * costs.wear + (costs.change if previous and state is not previous else 0.0)
        previous = state
    return total
