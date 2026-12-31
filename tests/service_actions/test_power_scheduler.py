"""Unit tests for charging power scheduling helpers."""

from datetime import UTC, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.charging.deadline_solver import resolve_deadline
from custom_components.electricity_prices.logic.charging.energy_calculator import calculate_energy_needed
from custom_components.electricity_prices.logic.charging.power_scheduler import (
    apply_segment_constraints,
    build_power_schedule,
)


def _make_intervals(prices: list[float], base: datetime = datetime(2026, 1, 1, tzinfo=UTC)) -> list[dict[str, object]]:
    return [
        {
            "startsAt": (base + timedelta(minutes=15 * index)).isoformat(),
            "total": price,
            "level": "NORMAL",
        }
        for index, price in enumerate(prices)
    ]


def test_continuous_mode_uses_partial_last_interval_power() -> None:
    """Continuous mode should reduce the last interval power when possible."""
    result = build_power_schedule(
        _make_intervals([0.20, 0.10, 0.15]),
        2.5,
        max_charge_power_w=4000,
        min_charge_power_w=1000,
        charging_efficiency=1.0,
    )

    assert result["mode"] == "continuous"
    assert result["total_grid_energy_kwh"] == 2.5
    assert sorted(interval["power_w"] for interval in result["intervals"]) == [2000, 4000, 4000]


def test_stepped_mode_uses_smallest_sufficient_step() -> None:
    """Stepped mode should choose the smallest allowed step that finishes the plan."""
    result = build_power_schedule(
        _make_intervals([0.20, 0.10, 0.15]),
        2.5,
        max_charge_power_w=4000,
        charge_power_steps_w=[1000, 2000, 4000],
        charging_efficiency=1.0,
    )

    assert result["mode"] == "stepped"
    assert result["total_grid_energy_kwh"] == 2.5
    assert sorted(interval["power_w"] for interval in result["intervals"]) == [2000, 4000, 4000]


def test_a_long_charge_adds_up_to_its_target() -> None:
    """60 kWh from 0 to 85 %: rounding every quarter hour used to leave the sum short of the target."""
    efficiency = 0.75**0.5
    result = build_power_schedule(
        _make_intervals([0.10 + index / 10000 for index in range(192)]),
        calculate_energy_needed(0.0, 51.0, efficiency),
        max_charge_power_w=3700,
        min_charge_power_w=100,
        charging_efficiency=efficiency,
    )

    assert result["total_stored_energy_kwh"] >= 51.0 - 1e-6


def test_a_grid_limit_between_two_steps_takes_the_lower_one() -> None:
    """8 kW is no step of this charger."""
    result = build_power_schedule(
        _make_intervals([0.10] * 40),
        10.0,
        max_charge_power_w=11000,
        charging_efficiency=0.93,
        charge_power_steps_w=[1380, 4140, 11000],
        grid_import_limit_w=8000,
    )

    assert result["effective_max_power_w"] == 4140
    assert {interval["power_w"] for interval in result["intervals"]} <= {1380, 4140}


@pytest.mark.parametrize(
    "limits",
    [
        pytest.param({"max_charge_power_w": 1000}, id="charger"),
        pytest.param({"max_charge_power_w": 11000, "grid_import_limit_w": 1000}, id="grid"),
    ],
)
def test_no_step_within_the_limits_plans_nothing(limits: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="no_power_step_fits"):
        build_power_schedule(
            _make_intervals([0.10]),
            1.0,
            charging_efficiency=1.0,
            charge_power_steps_w=[1380, 4140],
            **limits,
        )


def test_apply_segment_constraints_bridges_and_trims_to_target() -> None:
    """Bridging isolated cheap intervals must not leave more energy than requested.

    Direct unit-level regression for the ``max_cycles_per_day`` overcharge bug: bridging
    fills the gaps between segments with extra (non-essential) intervals, and the
    subsequent trim step must remove exactly that surplus again.
    """
    candidates = _make_intervals([0.10, 0.80, 0.11, 0.90, 0.12, 0.95, 0.50, 0.60])
    schedule = build_power_schedule(candidates, 3.0, max_charge_power_w=4000, charging_efficiency=1.0)
    assert schedule["total_grid_energy_kwh"] == 3.0
    assert len(schedule["segments"]) == 3  # three isolated cheap intervals

    schedule, warnings = apply_segment_constraints(
        schedule,
        candidates,
        charging_efficiency=1.0,
        max_cycles_per_day=1,
        day_timezone=UTC,
        target_grid_energy_kwh=3.0,
        interval_minutes=15,
    )

    assert warnings == []
    assert len(schedule["segments"]) == 1
    assert schedule["total_grid_energy_kwh"] == 3.0
    assert [interval["total"] for interval in schedule["intervals"]] == [0.10, 0.80, 0.11]


def test_apply_segment_constraints_never_trims_below_target() -> None:
    """Trimming must never drop the plan below the required energy.

    Fixed-power mode cannot reduce the last interval's power, so it can legitimately
    overshoot the target by up to one interval's energy. This is expected physical
    behavior (not constraint bridging) and must survive trimming unchanged.
    """
    candidates = _make_intervals([0.10, 0.20])
    schedule = build_power_schedule(candidates, 1.5, max_charge_power_w=4000, charging_efficiency=1.0)
    assert schedule["total_grid_energy_kwh"] == 2.0  # rounded up from 1.5

    schedule, warnings = apply_segment_constraints(
        schedule,
        candidates,
        charging_efficiency=1.0,
        day_timezone=UTC,
        target_grid_energy_kwh=1.5,
        interval_minutes=15,
    )

    assert warnings == []
    assert schedule["total_grid_energy_kwh"] == 2.0  # both intervals kept
    assert len(schedule["intervals"]) == 2


def test_apply_segment_constraints_respects_protected_starts() -> None:
    """Protected intervals (e.g. deadline-critical) must survive trimming.

    Even when a protected interval is the most expensive edge of the merged segment,
    trimming must skip it and remove the next-best removable edge instead.
    """
    candidates = _make_intervals([0.80, 0.95, 0.95, 0.05])
    protected_start = candidates[0]["startsAt"]

    schedule = build_power_schedule(candidates, 2.0, max_charge_power_w=4000, charging_efficiency=1.0)
    assert [interval["total"] for interval in schedule["intervals"]] == [0.80, 0.05]

    schedule, warnings = apply_segment_constraints(
        schedule,
        candidates,
        charging_efficiency=1.0,
        max_cycles_per_day=1,
        day_timezone=UTC,
        target_grid_energy_kwh=2.0,
        protected_starts=frozenset({protected_start}),
        interval_minutes=15,
    )

    assert warnings == []
    assert schedule["total_grid_energy_kwh"] == 2.0
    starts = {interval["startsAt"] for interval in schedule["intervals"]}
    assert protected_start in starts


def _limit_to_one_cycle_a_day(candidates: list[dict[str, object]], energy: float, day_timezone: tzinfo) -> list[str]:
    """Plan at 4 kW with one cycle a day and return the starts of the segments."""
    schedule = build_power_schedule(candidates, energy, max_charge_power_w=4000, charging_efficiency=1.0)
    schedule, warnings = apply_segment_constraints(
        schedule,
        candidates,
        charging_efficiency=1.0,
        max_cycles_per_day=1,
        day_timezone=day_timezone,
        target_grid_energy_kwh=energy,
    )
    assert warnings == []
    return [segment["start"] for segment in schedule["segments"]]


def test_max_cycles_applies_to_each_day_of_a_longer_range() -> None:
    """One cheap quarter hour on each of two days is one cycle a day, not two in one."""
    prices = [0.50] * 192
    prices[8] = prices[96 + 8] = 0.10
    candidates = _make_intervals(prices)

    starts = _limit_to_one_cycle_a_day(candidates, 2.0, UTC)

    assert starts == [candidates[8]["startsAt"], candidates[96 + 8]["startsAt"]]


def test_a_segment_over_midnight_counts_on_the_day_it_begins() -> None:
    """The evening's cycle may run into the next day, which still has its own."""
    base = datetime(2026, 1, 1, 23, 0, tzinfo=UTC)
    # 23:45 and 00:00, then 01:00 on the second day
    candidates = _make_intervals([0.9, 0.9, 0.9, 0.1, 0.1, 0.9, 0.9, 0.9, 0.2, 0.9], base)

    starts = _limit_to_one_cycle_a_day(candidates, 3.0, UTC)

    assert starts == [candidates[3]["startsAt"], candidates[8]["startsAt"]]


@pytest.mark.parametrize(
    ("day_timezone", "segments"),
    [pytest.param(UTC, 1, id="one-day-in-utc"), pytest.param(ZoneInfo("Europe/Berlin"), 2, id="two-days-in-berlin")],
)
def test_the_day_is_that_of_the_home(day_timezone: tzinfo, segments: int) -> None:
    """22:30 and 23:30 UTC are on two days of a home an hour ahead."""
    base = datetime(2026, 1, 1, 22, 30, tzinfo=UTC)
    candidates = _make_intervals([0.1, 0.9, 0.9, 0.9, 0.1], base)

    assert len(_limit_to_one_cycle_a_day(candidates, 2.0, day_timezone)) == segments


def test_resolve_deadline_next_peak_period() -> None:
    """Deadline helper should resolve the next future peak period start."""
    now = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    home_tz = ZoneInfo("UTC")
    coordinator_data = {
        "pricePeriods": {
            "peak_price": {
                "periods": [
                    {
                        "start": datetime(2026, 1, 1, 1, 0, tzinfo=UTC),
                        "end": datetime(2026, 1, 1, 2, 0, tzinfo=UTC),
                    }
                ]
            }
        }
    }

    deadline, source = resolve_deadline(
        coordinator_data=coordinator_data,
        now=now,
        home_tz=home_tz,
        must_reach_by_event="next_peak_period",
    )

    assert deadline == datetime(2026, 1, 1, 1, 0, tzinfo=UTC)
    assert source == "next_peak_period"
