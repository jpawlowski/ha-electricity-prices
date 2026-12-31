"""The planner of `logic/battery`, against a full search and by what has to hold for every plan."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise, product
import math
import random
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.battery import Battery, Plan, Quarter, State, plan_battery, planner
from custom_components.electricity_prices.logic.battery.model import Cell, move

START = datetime(2026, 1, 1, tzinfo=UTC)
_SMALL = 1e-6


def quarters_of(
    prices: list[float],
    *,
    sell: float | None = None,
    consumption: float = 0.1,
    sun: list[float] | None = None,
) -> list[Quarter]:
    """Return quarter hours from the start on."""
    return [
        Quarter(START + timedelta(minutes=15 * index), price, sell, consumption, sun[index] if sun else 0.0)
        for index, price in enumerate(prices)
    ]


def states_of(plan: Plan) -> list[State]:
    return [step.state for step in plan.steps]


def _random_case(seed: int, length: int) -> tuple[list[Quarter], Battery]:
    draw = random.Random(seed)
    quarters = [
        Quarter(
            START + timedelta(minutes=15 * index),
            draw.choice([0.05, 0.15, 0.3, 0.5, -0.02]),
            draw.choice([None, 0.08, 0.4, -0.05]),
            draw.choice([0, 0.1, 0.4]),
            draw.choice([0, 0, 0.3, 0.8]),
        )
        for index in range(length)
    ]
    battery = Battery(
        capacity_kwh=draw.choice([1, 2, 10]),
        soc_percent=draw.uniform(0, 100),
        charge_power_w=draw.choice([800, 3000]),
        discharge_power_w=draw.choice([800, 3000]),
        reserve_percent=draw.choice([0, 10, 30]),
        target_percent=draw.choice([60, 100]),
        round_trip_efficiency=draw.choice([0.7, 0.9, 1.0]),
        min_advantage=draw.choice([0, 0.05]),
        may_charge_from_grid=draw.random() < 0.8,
        may_feed_in=draw.random() < 0.6,
    )
    return quarters, battery


def _cheapest_by_full_search(quarters: list[Quarter], battery: Battery) -> tuple[float, float]:
    """Return the least any sequence of states costs that keeps the rules, and what the planner's one costs."""
    cell = Cell.of(battery)
    ahead = [planner._ahead(quarter, 1.0) for quarter in quarters]  # noqa: SLF001 - The same costs as the planner's.
    if not any(quarter.consumption_kwh for quarter in quarters):
        cell = replace(cell, may_charge=False)
    costs = planner._costs(quarters, battery, cell, planner.CHANGE_SHARE)  # noqa: SLF001
    stored = battery.soc_percent / 100 * cell.capacity

    def keeps_the_rules(sequence: tuple[State, ...]) -> bool:
        previous, age, energy = None, planner.MINIMUM_QUARTERS, stored
        for state, quarter in zip(sequence, ahead, strict=True):
            after, _, does = planner._try(cell, costs, quarter, state, energy)  # noqa: SLF001
            offered = planner._offered(cell, quarter)  # noqa: SLF001
            if not does:
                return False
            forced = previous in offered and age < planner.MINIMUM_QUARTERS
            if state is not previous and forced and planner._try(cell, costs, quarter, previous, energy)[2]:  # noqa: SLF001
                return False
            age = min(age + 1, planner.MINIMUM_QUARTERS) if state is previous else 1
            previous, energy = state, after
        return True

    def cost(sequence: list[State]) -> float:
        return planner._total(sequence, ahead, cell, costs, stored, None)  # noqa: SLF001

    offered = [planner._offered(cell, quarter) for quarter in ahead]  # noqa: SLF001
    least = min(cost(list(sequence)) for sequence in product(*offered) if keeps_the_rules(sequence))
    return least, cost(states_of(plan_battery(quarters, battery)))


@pytest.mark.unit
@pytest.mark.parametrize("block", range(6))
def test_as_cheap_as_a_full_search(block: int) -> None:
    """Every sequence of states over a few quarter hours is tried."""
    for seed in range(block * 25, (block + 1) * 25):
        quarters, battery = _random_case(seed, 4 + seed % 3)

        least, planned = _cheapest_by_full_search(quarters, battery)

        assert planned <= least + 0.001, f"seed {seed}"


def _day(seed: int) -> tuple[list[Quarter], Battery]:
    """Return two days with a price wave, noise, a house and a sun."""
    draw = random.Random(seed)
    sell = draw.choice([None, 0.08, -0.03])
    quarters = [
        Quarter(
            START + timedelta(minutes=15 * index),
            0.25 + 0.2 * math.sin(index / 11 + seed) + draw.random() * 0.06,
            sell,
            draw.random() * 0.2,
            max(0.0, math.sin((index % 96 - 28) / 44 * math.pi)) * draw.random() * 0.8,
        )
        for index in range(192)
    ]
    size, power = draw.choice([(2, 800), (10, 5000), (5, 2500), (30, 1500)])
    battery = Battery(
        capacity_kwh=size,
        soc_percent=draw.uniform(0, 100),
        charge_power_w=power,
        discharge_power_w=power,
        reserve_percent=draw.choice([5, 10, 25]),
        target_percent=draw.choice([80, 100]),
        min_advantage=draw.choice([0, 0.05]),
        may_charge_from_grid=draw.random() < 0.7,
        may_feed_in=draw.random() < 0.5,
    )
    return quarters, battery


@pytest.mark.unit
@pytest.mark.parametrize("seed", range(24))
def test_what_holds_for_every_plan(seed: int) -> None:
    """The limits of the battery, the energy of each quarter hour and the permissions."""
    quarters, battery = _day(seed)
    share = 0.4
    one_way = math.sqrt(battery.round_trip_efficiency)

    plan = plan_battery(quarters, battery, running_share=share, current_state=list(State)[seed % 4])

    stored = battery.soc_percent / 100 * battery.capacity_kwh
    reserve = battery.reserve_percent / 100 * battery.capacity_kwh
    for index, (quarter, step) in enumerate(zip(quarters, plan.steps, strict=True)):
        part = share if index == 0 else 1.0
        after = step.soc_percent / 100 * battery.capacity_kwh
        charged = step.from_sun_kwh + step.from_grid_to_battery_kwh

        assert after - stored == pytest.approx(charged * one_way - step.from_battery_kwh / one_way)
        # What goes into the house and the grid comes from somewhere
        assert step.from_grid_kwh + quarter.sun_kwh * part + step.from_battery_kwh == pytest.approx(
            step.to_grid_kwh + quarter.consumption_kwh * part + charged
        )
        assert -_SMALL <= after <= battery.capacity_kwh + _SMALL
        assert after >= min(stored, reserve) - _SMALL
        assert charged <= battery.charge_power_w / 4000 * part + _SMALL
        assert step.from_battery_kwh <= battery.discharge_power_w / 4000 * part + _SMALL
        assert step.from_grid_to_battery_kwh <= _SMALL or (battery.may_charge_from_grid and step.state is State.CHARGE)
        assert step.state is not State.FEED or (battery.may_feed_in and quarter.sell_price is not None)
        # Charging and feeding in do what they say for as long as they are said
        assert step.state is not State.CHARGE or step.from_grid_to_battery_kwh > 0
        if step.state is State.FEED:
            surplus = max(0.0, (quarter.sun_kwh - quarter.consumption_kwh) * part)
            room = (battery.capacity_kwh - stored) / one_way
            assert step.to_grid_kwh > surplus - min(surplus, battery.charge_power_w / 4000 * part, room)
        assert (
            step.from_grid_to_battery_kwh <= _SMALL
            or after
            <= max(stored, battery.target_percent / 100 * battery.capacity_kwh) + _SMALL + step.from_sun_kwh * one_way
        )
        stored = after


@pytest.mark.unit
@pytest.mark.parametrize("seed", range(24))
def test_no_plan_is_worse_than_normal_all_the_time(seed: int) -> None:
    """By the money, the wear and the changes of state together, so `saving` can lack the wear spared."""
    quarters, battery = _day(seed)

    plan = plan_battery(quarters, battery)

    wear = battery.min_advantage * (
        sum(step.from_battery_kwh for step in plan.steps) - _delivered_when_normal(quarters, battery)
    )
    assert plan.saving - wear >= -_SMALL


def _delivered_when_normal(quarters: list[Quarter], battery: Battery) -> float:
    """Return what the battery gives the house when it is normal all the time."""
    cell = Cell.of(battery)
    stored = battery.soc_percent / 100 * cell.capacity
    delivered = 0.0
    for quarter in quarters:
        net = quarter.sun_kwh - quarter.consumption_kwh
        stored, *_, out = move(cell, State.NORMAL, stored, max(0.0, net), max(0.0, -net), 1.0)
        delivered += out
    return delivered


@pytest.mark.unit
def test_a_cheap_night_is_charged_for_a_dear_evening() -> None:
    """With the numbers behind each change."""
    prices = [0.10] * 8 + [0.30] * 16 + [0.50] * 8
    battery = Battery(2, 10, 800, 800, may_charge_from_grid=True)

    plan = plan_battery(quarters_of(prices), battery)

    first = plan.changes[0]
    assert (first.index, first.state, first.reason.code) == (0, State.CHARGE, "cheap_charge")
    assert first.reason.numbers["price"] == 0.10
    assert first.reason.numbers["price_with_losses"] == pytest.approx(0.10 / 0.75)
    assert first.reason.numbers["later_price"] > 0.30
    assert State.NORMAL in states_of(plan)[24:]
    assert plan.saving > 0.2


@pytest.mark.unit
def test_nothing_is_charged_or_fed_without_permission() -> None:
    prices = [0.10] * 8 + [0.60] * 8

    plan = plan_battery(quarters_of(prices, sell=0.50), Battery(2, 50, 800, 800))

    assert set(states_of(plan)) <= {State.NORMAL, State.HOLD}


@pytest.mark.unit
def test_a_high_feed_in_price_is_sold_to_where_allowed() -> None:
    prices = [0.20] * 4 + [0.25] * 4 + [0.20] * 8
    sell = [0.05] * 4 + [0.60] * 4 + [0.05] * 8
    quarters = [
        Quarter(START + timedelta(minutes=15 * index), buy, paid, 0.05)
        for index, (buy, paid) in enumerate(zip(prices, sell, strict=True))
    ]

    plan = plan_battery(quarters, Battery(2, 80, 800, 800, may_feed_in=True))

    assert states_of(plan)[4:8] == [State.FEED] * 4
    change = next(change for change in plan.changes if change.state is State.FEED)
    assert change.reason.code == "sells_high"
    assert change.reason.numbers["price"] == 0.60


@pytest.mark.unit
def test_sun_is_sold_rather_than_stored_where_that_pays() -> None:
    """At the reserve the battery has nothing to give, and `feed` still sends the sun to the grid."""
    quarters = [
        Quarter(START + timedelta(minutes=15 * index), 0.30, 0.25 if index < 4 else 0.01, 0.05, sun)
        for index, sun in enumerate([0.3] * 8 + [0.0] * 24)
    ]

    plan = plan_battery(quarters, Battery(1, 10, 800, 800, may_feed_in=True))

    assert states_of(plan)[:4] == [State.FEED] * 4
    assert all(step.from_grid_to_battery_kwh == 0 and step.to_grid_kwh > 0.2 for step in plan.steps[:4])


@pytest.mark.unit
def test_energy_is_kept_for_the_dearer_hours() -> None:
    plan = plan_battery(quarters_of([0.25] * 8 + [0.60] * 8), Battery(2, 40, 800, 800))

    assert plan.changes[0].reason.code == "kept_for_later"
    assert plan.changes[0].reason.numbers == {"price": 0.25, "later_price": pytest.approx(0.60)}
    # 0.52 kWh come out of it, a bit over five dear quarter hours
    assert states_of(plan)[:8] == [State.HOLD] * 8
    assert states_of(plan)[8:13] == [State.NORMAL] * 5


@pytest.mark.unit
def test_at_the_reserve_it_holds() -> None:
    plan = plan_battery(quarters_of([0.60] * 4), Battery(2, 10, 800, 800), current_state=State.HOLD)

    assert states_of(plan) == [State.HOLD] * 4
    assert plan.changes[0].reason.code == "at_reserve"


@pytest.mark.unit
@pytest.mark.parametrize("current", [State.NORMAL, State.HOLD])
def test_where_two_states_do_the_same_the_battery_stays_in_its_own(current: State) -> None:
    """An empty battery without sun does nothing either way."""
    plan = plan_battery(quarters_of([0.3] * 8), Battery(2, 10, 800, 800), current_state=current)

    assert states_of(plan) == [current] * 8


@pytest.mark.unit
@pytest.mark.parametrize("seed", range(24))
def test_a_state_lasts_two_quarter_hours(seed: int) -> None:
    """Except where the plan ends, or is the plain one, which does not change at all."""
    quarters, battery = _day(seed)

    states = states_of(plan_battery(quarters, battery))

    changes = [index for index in range(1, len(states)) if states[index] is not states[index - 1]]
    # Charging and feeding in end where no more energy moves, however short that was
    assert all(
        later - earlier >= planner.MINIMUM_QUARTERS or states[earlier] in (State.CHARGE, State.FEED)
        for earlier, later in pairwise(changes)
    )


@pytest.mark.unit
def test_a_new_plan_keeps_a_state_that_just_began() -> None:
    prices = [0.60] * 8
    plan = plan_battery(quarters_of(prices), Battery(2, 80, 800, 800), current_state=State.HOLD, quarters_in_state=1)

    assert states_of(plan)[0] is State.HOLD
    assert states_of(plan)[1:] == [State.NORMAL] * 7


@pytest.mark.unit
def test_the_steps_are_quarter_hours_across_the_change_of_the_clocks() -> None:
    berlin = ZoneInfo("Europe/Berlin")
    first = datetime(2026, 10, 25, 0, 45, tzinfo=UTC)
    quarters = [Quarter((first + timedelta(minutes=15 * index)).astimezone(berlin), 0.3) for index in range(3)]

    plan = plan_battery(quarters, Battery(2, 50, 800, 800))

    assert all(step.end.timestamp() - step.start.timestamp() == 900 for step in plan.steps)


@pytest.mark.unit
def test_without_a_quarter_hour_there_is_no_plan() -> None:
    with pytest.raises(ValueError, match="quarter hour"):
        plan_battery([], Battery(2, 50, 800, 800))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("capacity_kwh", 0),
        ("soc_percent", math.nan),
        ("charge_power_w", -1),
        ("discharge_power_w", math.inf),
        ("reserve_percent", 120),
        ("target_percent", -1),
        ("round_trip_efficiency", 0),
        ("round_trip_efficiency", 1.1),
        ("min_advantage", -0.01),
    ],
)
def test_a_battery_that_cannot_be_is_refused(field: str, value: float) -> None:
    with pytest.raises(ValueError, match=field):
        replace(Battery(2, 50, 800, 800), **{field: value})


@pytest.mark.unit
def test_charging_ends_at_the_target() -> None:
    plan = plan_battery(
        quarters_of([0.10] * 24 + [0.40] * 16),
        Battery(2, 10, 800, 800, target_percent=80, may_charge_from_grid=True),
    )

    charging = [step for step in plan.steps if step.state is State.CHARGE]
    assert charging
    assert all(step.from_grid_to_battery_kwh > 0 for step in charging)
    assert max(step.soc_percent for step in plan.steps) == pytest.approx(80)


@pytest.mark.unit
def test_no_more_is_bought_than_the_house_is_expected_to_use() -> None:
    """4.4 kWh of use are ahead, and the battery could hold twice as much."""
    plan = plan_battery(
        quarters_of([0.05] * 8 + [0.30] * 88, consumption=0.05),
        Battery(10, 10, 5000, 5000, may_charge_from_grid=True),
    )

    # Bought in whole quarter hours of 1.25 kWh, so the last one may reach past the use
    assert sum(step.from_grid_to_battery_kwh for step in plan.steps) <= 4.8 / 0.75 + _SMALL
    assert plan.steps[-1].soc_percent < 15


@pytest.mark.unit
def test_with_no_way_out_of_the_battery_nothing_is_bought() -> None:
    plan = plan_battery(quarters_of([0.05] * 8 + [0.30] * 32), Battery(2, 10, 800, 0, may_charge_from_grid=True))

    assert all(step.from_grid_to_battery_kwh == 0 for step in plan.steps)


@pytest.mark.unit
def test_without_knowing_the_house_nothing_is_bought() -> None:
    plan = plan_battery(
        quarters_of([0.05] * 8 + [0.60] * 32, consumption=0.0, sell=0.01),
        Battery(2, 50, 800, 800, may_charge_from_grid=True, may_feed_in=True),
    )

    assert all(step.from_grid_to_battery_kwh == 0 for step in plan.steps)
    assert all(step.to_grid_kwh == 0 for step in plan.steps)
    assert {change.reason.code for change in plan.changes} == {"no_consumption"}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("sun", "code", "numbers"),
    [
        pytest.param([0.0] * 4, "covers_house", {"price": 0.3}, id="house"),
        pytest.param([0.3] * 4, "stores_sun", {"price": 0.3, "surplus_kwh": pytest.approx(0.2)}, id="sun"),
    ],
)
def test_why_it_is_normal(sun: list[float], code: str, numbers: dict[str, float]) -> None:
    plan = plan_battery(quarters_of([0.3] * 4, sun=sun), Battery(2, 50, 800, 800))

    assert plan.changes[0].reason.code == code
    assert plan.changes[0].reason.numbers == numbers


@pytest.mark.unit
def test_a_gain_below_the_minimum_advantage_is_not_taken() -> None:
    plan = plan_battery(quarters_of([0.02] * 4), Battery(2, 50, 800, 800, min_advantage=0.05))

    assert states_of(plan) == [State.HOLD] * 4
    assert plan.changes[0].reason.code == "not_worth_it"
