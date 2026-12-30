"""Say why a plan changes the state, from the plan itself."""

from collections.abc import Sequence

from .model import Battery, Cell, Change, Quarter, Reason, State, Step

_NOTHING = 1e-6


def changes_of(
    quarters: Sequence[Quarter], steps: Sequence[Step], cell: Cell, battery: Battery, *, blind: bool = False
) -> tuple[Change, ...]:
    """
    Return the first step and every step with another state than the one before.

    `blind` says that the grid may charge the battery and does not, as nothing is known of the house.
    """
    stored = min(100.0, max(0.0, battery.soc_percent))
    changes: list[Change] = []
    for index, step in enumerate(steps):
        if index and step.state is steps[index - 1].state:
            continue
        before = steps[index - 1].soc_percent if index else stored
        reason = _reason(index, quarters, steps, cell, before)
        if blind and step.state in (State.NORMAL, State.HOLD) and reason.code != "stores_sun":
            reason = Reason("no_consumption", {"price": quarters[index].buy_price})
        changes.append(Change(index, step.state, reason))
    return tuple(changes)


def _later_price(start: int, quarters: Sequence[Quarter], steps: Sequence[Step]) -> float | None:
    """Return the mean price of what the battery covers of the house from `start` on."""
    energy = money = 0.0
    for quarter, step in zip(quarters[start:], steps[start:], strict=True):
        used = max(0.0, step.from_battery_kwh - step.to_grid_kwh)
        energy += used
        money += used * quarter.buy_price
    return money / energy if energy > _NOTHING else None


def _reason(index: int, quarters: Sequence[Quarter], steps: Sequence[Step], cell: Cell, soc_percent: float) -> Reason:
    """Return why the battery is in the state of a step, `soc_percent` being what it starts with."""
    quarter, step = quarters[index], steps[index]
    end = index
    while end < len(steps) and steps[end].state is step.state:
        end += 1
    later = _later_price(end, quarters, steps)
    numbers = {"price": quarter.buy_price}
    if later is not None:
        numbers["later_price"] = later
    match step.state:
        case State.CHARGE:
            code = "cheap_charge"
            numbers["price_with_losses"] = quarter.buy_price / cell.one_way**2
        case State.FEED:
            code = "sells_high"
            numbers["price"] = quarter.sell_price or 0.0
        case State.HOLD:
            if soc_percent / 100 * cell.capacity <= cell.reserve + _NOTHING:
                code = "at_reserve"
                numbers = {"price": quarter.buy_price, "soc_percent": soc_percent}
            elif later is not None and later > quarter.buy_price:
                code = "kept_for_later"
            else:
                code = "not_worth_it"
                numbers = {"price": quarter.buy_price}
        case _:
            numbers = {"price": quarter.buy_price}
            if step.from_sun_kwh > _NOTHING:
                code = "stores_sun"
                numbers["surplus_kwh"] = quarter.sun_kwh - quarter.consumption_kwh
            elif step.from_battery_kwh <= _NOTHING and soc_percent / 100 * cell.capacity <= cell.reserve + _NOTHING:
                # Holding and covering the house come to the same here, and the plan names the simpler one
                code = "at_reserve"
                numbers["soc_percent"] = soc_percent
            else:
                code = "covers_house"
    return Reason(code, numbers)
