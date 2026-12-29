"""The planning behind plan_battery, without Home Assistant."""

from math import sqrt
import random
import time

import pytest

from custom_components.electricity_prices.logic.charging import BalconyBattery, plan_balcony_battery, price_bands


def battery(**changes: float) -> BalconyBattery:
    """Return 2 kWh with 10 % reserve, charged to 80 % with 800 W, feeding a house that draws 200 W."""
    values: dict[str, float] = {
        "capacity_kwh": 2.0,
        "reserve_percent": 10.0,
        "target_percent": 80.0,
        "charge_power_w": 800.0,
        "consumption_w": 200.0,
        "round_trip_efficiency": 0.75,
        "min_advantage": 0.05,
    }
    return BalconyBattery(**{**values, **changes})


def day(*spans: tuple[int, float]) -> list[float]:
    """Return quarter hours from spans of hours and their price."""
    return [price for hours, price in spans for _ in range(hours * 4)]


NIGHT_AND_EVENING = day((6, 0.18), (11, 0.30), (4, 0.42), (3, 0.30))


@pytest.mark.unit
def test_a_cheap_night_is_charged_for_a_dear_day() -> None:
    """1.4 kWh into the battery take 1.62 from the grid: 8 quarter hours of 0.2 and 0.017 of a ninth."""
    block = plan_balcony_battery(NIGHT_AND_EVENING, battery(), soc_percent=10, may_charge=True).block

    assert block
    assert (block.first, block.quarters) == (0, 9)
    assert block.energy_kwh == pytest.approx(1.4 / sqrt(0.75))
    assert block.cost == pytest.approx(0.18 * 1.4 / sqrt(0.75))
    # 16 quarter hours at 42 ct and 8 and a quarter at 30 ct come back. The advantage chooses, it is no cost.
    back = 1.4 * sqrt(0.75)
    assert block.saving == pytest.approx(0.8 * 0.42 + (back - 0.8) * 0.30 - block.cost)


@pytest.mark.unit
def test_the_last_quarter_hour_costs_only_what_is_used_of_it() -> None:
    """0.21 kWh are missing: 0.2 at 5 ct and 0.01 at 35 ct, not two quarter hours at the average."""
    almost_full = 80 - 0.21 * sqrt(0.75) / 2 * 100
    prices = [0.05, 0.35, *day((2, 0.90))]

    block = plan_balcony_battery(
        prices, battery(charge_power_w=420, consumption_w=4000), soc_percent=almost_full, may_charge=True
    ).block

    assert block
    assert (block.quarters, block.energy_kwh) == (2, pytest.approx(0.21))
    assert block.cost == pytest.approx(0.105 * 0.05 + 0.105 * 0.35)


@pytest.mark.unit
def test_less_than_half_an_hour_of_charging_is_none() -> None:
    """At 800 W half an hour is 0.4 kWh."""
    plan = plan_balcony_battery(NIGHT_AND_EVENING, battery(), soc_percent=65, may_charge=True)

    assert plan.block is None
    assert plan.reason in {"battery_full", "not_worth_it"}


@pytest.mark.unit
def test_losses_decide() -> None:
    """25 ct at night cost 38.3 ct with losses and advantage: more than the 36 ct of the evening."""
    mild = day((6, 0.25), (11, 0.30), (4, 0.36), (3, 0.30))

    assert plan_balcony_battery(mild, battery(), soc_percent=10, may_charge=True).reason == "not_worth_it"
    assert plan_balcony_battery(mild, battery(round_trip_efficiency=0.95), soc_percent=10, may_charge=True).block


@pytest.mark.unit
def test_what_is_below_the_reserve_earns_nothing() -> None:
    """From 5 % up to a target of 35 %, only what lies above 30 % comes back."""
    block = plan_balcony_battery(
        NIGHT_AND_EVENING, battery(reserve_percent=30, target_percent=35), soc_percent=5, may_charge=True
    ).block

    assert block is None


@pytest.mark.unit
def test_the_energy_in_the_battery_takes_the_dearest_hours_first() -> None:
    """With 60 % there is enough for the dear evening, and 22 ct are not worth buying for."""
    prices = day((6, 0.18), (11, 0.22), (4, 0.45), (3, 0.22))

    assert plan_balcony_battery(prices, battery(), soc_percent=10, may_charge=True).block
    assert plan_balcony_battery(prices, battery(), soc_percent=60, may_charge=True).block is None


@pytest.mark.unit
def test_the_evening_before_the_block_leaves_room_for_more() -> None:
    """What is used at 42 ct before the night is bought back in it."""
    prices = day((4, 0.42), (6, 0.18), (8, 0.30), (4, 0.42))

    block = plan_balcony_battery(prices, battery(), soc_percent=80, may_charge=True).block

    assert block
    assert block.first >= 16
    assert block.energy_kwh > 0.8


@pytest.mark.unit
def test_nothing_is_charged_without_permission_or_state_of_charge() -> None:
    """The bands are there all the same."""
    for plan in (
        plan_balcony_battery(NIGHT_AND_EVENING, battery(), soc_percent=10),
        plan_balcony_battery(NIGHT_AND_EVENING, battery(), may_charge=True),
    ):
        assert plan.block is None
        assert plan.reason == "charging_not_allowed"
        assert len(plan.bands) == 96


@pytest.mark.unit
def test_a_block_of_today_is_not_lost_to_a_better_one_tomorrow() -> None:
    """There is one block a day; a paid noon today comes before the one planned for tomorrow."""
    today = day((2, 0.30), (3, -0.05), (4, 0.30), (3, 0.45))
    prices = today + day((12, 0.30), (3, -0.20), (6, 0.30), (3, 0.45))

    alone = plan_balcony_battery(prices, battery(), soc_percent=50, may_charge=True).block
    block = plan_balcony_battery(prices, battery(), soc_percent=50, may_charge=True, next_day=len(today)).block

    assert alone and alone.first >= len(today)
    assert block and block.first < len(today)


@pytest.mark.unit
def test_only_the_rest_of_the_running_quarter_hour_takes_energy() -> None:
    """At 14:14 a minute of it is left: the stored energy then covers the next dear quarter hours instead."""
    prices = [0.90, 0.10, 0.10, 0.60, 0.60, 0.60, 0.60]
    # 0.05 kWh stored above the reserve deliver one quarter hour of 200 W.
    soc = 10 + 0.05 / sqrt(0.75) / 2 * 100

    full = plan_balcony_battery(prices, battery(), soc_percent=soc, may_charge=True, first=1).block
    last_minute = plan_balcony_battery(
        prices, battery(), soc_percent=soc, may_charge=True, first=1, running_share=1 / 15
    ).block

    # With the whole quarter hour the energy is gone there, and all four later ones are bought for. With a minute of
    # it, nearly all of the energy is still there for one of them.
    assert full and last_minute
    assert full.saving > last_minute.saving * 1.5


@pytest.mark.unit
@pytest.mark.parametrize(("quarters", "first"), [(8, 8), (8, 7), (1, 0)], ids=["past-the-end", "one-left", "one-only"])
def test_without_time_for_half_an_hour_the_battery_is_not_called_full(quarters: int, first: int) -> None:
    """An empty battery with no quarter hours left has its own reason."""
    plan = plan_balcony_battery([0.20] * quarters, battery(), soc_percent=10, may_charge=True, first=first)

    assert plan.reason == "no_time_left"


@pytest.mark.unit
def test_prices_closer_than_the_advantage_share_a_band() -> None:
    """A band is as wide as the advantage, and a flat day has one."""
    assert price_bands([0.20, 0.23, 0.26, 0.40], 0.05) == "0014"
    assert price_bands([0.20, 0.21, 0.22], 0.05) == "000"
    # The bands are counted from the cheapest price, so two that are close may still be neighbours.
    assert price_bands([0.20, 0.24, 0.26], 0.05) == "001"


@pytest.mark.unit
def test_cheap_quarter_hours_before_the_block_are_marked() -> None:
    """Using stored energy there would cost more than it saves."""
    plan = plan_balcony_battery(
        day((2, 0.22), (4, 0.18), (8, 0.45)), battery(), soc_percent=20, may_charge=True, first=1
    )

    assert plan.block
    assert plan.bands[: plan.block.first] == "-" * plan.block.first


def _household(
    prices: list[float], unit: BalconyBattery, soc: float, start: int, quarters: int, minutes_left: int
) -> tuple[float, float] | None:
    """
    Return what a block is chosen by and what it saves, running battery and house minute by minute; None if it is none.

    Independent of the planner: the state of charge is followed as energy with its floor and its target.
    """
    one_way = sqrt(unit.round_trip_efficiency)
    reserve = unit.reserve_percent / 100 * unit.capacity_kwh
    target = unit.target_percent / 100 * unit.capacity_kwh
    demand, power = unit.consumption_w / 60000, unit.charge_power_w / 60000

    def cover(energy: float, quarter_hours: list[int]) -> tuple[float, float, float]:
        saved, delivered = 0.0, 0.0
        for index in sorted(quarter_hours, key=lambda i: -prices[i]):
            for _ in range(15 if index else minutes_left):
                part = min(demand, max(0.0, energy - reserve) * one_way)
                energy -= part / one_way
                saved += part * prices[index]
                delivered += part
        return energy, saved, delivered

    stored = soc / 100 * unit.capacity_kwh
    _, without, _ = cover(stored, list(range(len(prices))))
    buy_back = sum(prices[start : start + quarters]) / quarters / unit.round_trip_efficiency + unit.min_advantage
    energy, before, _ = cover(stored, [i for i in range(start) if prices[i] > buy_back])
    at_start = energy
    bought, cost, used_quarters = 0.0, 0.0, 0
    for index in range(start, start + quarters):
        for _ in range(15):
            part = min(power, max(0.0, target - energy) / one_way)
            energy += part * one_way
            bought += part
            cost += part * prices[index]
            used_quarters = index - start + 1 if part > 1e-12 else used_quarters
    if used_quarters < quarters or bought < 30 * power - 1e-9:
        return None
    later = list(range(start + quarters, len(prices)))
    _, after, delivered = cover(energy, later)
    _, _, from_before = cover(at_start, later)
    saving = before + after - cost - without
    return saving - unit.min_advantage * (delivered - from_before), saving


@pytest.mark.unit
@pytest.mark.parametrize("seed", range(40))
def test_no_block_saves_more(seed: int) -> None:
    """On random curves with several valleys the block is the best there is, or nothing saves."""
    rng = random.Random(seed)
    prices: list[float] = []
    while len(prices) < 48:
        prices += [rng.uniform(-0.05, 0.5)] * rng.randint(1, 8)
    prices = prices[:48]
    # Powers that fill whole minutes, so that both count the same.
    unit = battery(
        capacity_kwh=rng.choice([1.0, 2.0, 5.0]),
        reserve_percent=rng.choice([0, 10, 30]),
        target_percent=rng.choice([50, 80, 100]),
        charge_power_w=rng.choice([400, 800, 2400]),
        consumption_w=rng.choice([100, 300, 1200]),
        round_trip_efficiency=rng.choice([0.64, 0.81]),
    )
    soc = rng.uniform(0, 90)
    minutes_left = rng.choice([15, 15, 8, 1])

    plan = plan_balcony_battery(prices, unit, soc_percent=soc, may_charge=True, running_share=minutes_left / 15)
    blocks = {
        (start, quarters): result
        for start in range(48)
        for quarters in range(2, 49 - start)
        if (result := _household(prices, unit, soc, start, quarters, minutes_left))
    }
    best = max([0.0, *(chosen for chosen, _ in blocks.values())])
    chosen, saved = blocks[(plan.block.first, plan.block.quarters)] if plan.block else (0.0, 0.0)

    assert chosen == pytest.approx(best, abs=0.004)
    assert (plan.block.saving if plan.block else 0.0) == pytest.approx(saved, abs=0.004)


@pytest.mark.unit
def test_two_days_of_a_large_battery_are_planned_quickly() -> None:
    """100 kWh, 48 hours, 200 W; it takes about 15 ms, the limit is generous for slow machines."""
    rng = random.Random(1)
    prices = [rng.uniform(0.05, 0.45) for _ in range(192)]
    unit = battery(capacity_kwh=100, charge_power_w=200)

    started = time.process_time()
    plan_balcony_battery(prices, unit, soc_percent=15, may_charge=True)

    assert time.process_time() - started < 0.5
