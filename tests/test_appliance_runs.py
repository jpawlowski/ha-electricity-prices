"""What the last runs of an appliance say about its next one."""

from typing import Any

import pytest

from custom_components.electricity_prices.logic.appliance_runs import (
    KEPT_APPLIANCES,
    KEPT_PROGRAMS,
    KEPT_RUNS,
    TYPICAL,
    completed,
    estimate,
    implausible,
    remember,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("energy", "minutes", "reason"),
    [
        (0.8, 180, None),
        (0.8, 2, "implausible_duration"),
        (0.8, 800, "implausible_duration"),
        (0.0, 120, "implausible_energy"),
        (20, 600, "implausible_energy"),
        # More than a household socket gives
        (3.0, 30, "implausible_energy"),
    ],
)
def test_implausible(energy: float, minutes: float, reason: str | None) -> None:
    """Readings no run can have do not count."""
    assert implausible(energy, minutes) == reason


@pytest.mark.parametrize(
    "runs",
    [[[1.0, 120], [0.1, 10]], [[0.1, 10], [1.0, 120]], [[1.0, 120], [1.0, 130], [0.1, 10]]],
)
def test_a_run_broken_off_does_not_count(runs: list[list[float]]) -> None:
    """A run far shorter than the usual one was cancelled."""
    assert completed(runs, TYPICAL["dishwasher"][1]) == [run for run in runs if run[1] >= 120]


def test_one_overlong_run_does_not_push_out_the_good_one() -> None:
    """Two runs have no usual duration between them: the kind of appliance says which to believe."""
    appliances: dict[str, Any] = {}
    remember(appliances, "a", "eco", [1.0, 120], "dishwasher")
    remember(appliances, "a", "eco", [1.4, 500], None)

    assert estimate(appliances["a"], "eco", None)["duration_minutes"] == 120
    assert completed([[1.0, 120], [1.4, 500]]) == [[1.0, 120], [1.4, 500]]


def test_runs_without_a_program_are_not_told_apart_by_duration() -> None:
    """A quick wash among them is as real as the long ones."""
    appliances: dict[str, Any] = {}
    for minutes in (190, 200, 30):
        remember(appliances, "a", "", [0.5, minutes], "washing_machine")

    assert estimate(appliances["a"], "", None)["runs"] == 3


def test_this_program_then_the_appliance_then_the_usual() -> None:
    """The estimate says where it is from."""
    appliances: dict[str, Any] = {}
    for energy, minutes in ((0.8, 190), (1.0, 200), (0.9, 210)):
        remember(appliances, "a", "eco", [energy, minutes], "dishwasher")
    remember(appliances, "a", "quick", [1.4, 60], None)

    assert estimate(appliances["a"], "eco", None) == {
        "energy_kwh": 0.9,
        "duration_minutes": 200,
        "source": "program",
        "runs": 3,
    }
    other = estimate(appliances["a"], "intensive", None)
    assert (other["source"], other["runs"]) == ("appliance", 4)
    assert estimate(None, "eco", "dryer") == {
        "energy_kwh": TYPICAL["dryer"][0],
        "duration_minutes": TYPICAL["dryer"][1],
        "source": "typical",
        "runs": 0,
    }
    assert estimate(None, "eco", None)["source"] == "none"


def test_old_ones_make_room() -> None:
    """Runs, programs and appliances are limited, the longest unused going first."""
    appliances: dict[str, Any] = {}
    for index in range(KEPT_RUNS + 3):
        remember(appliances, "a", "eco", [1.0, 100 + index], None)
    assert len(appliances["a"]["programs"]["eco"]) == KEPT_RUNS

    for index in range(KEPT_PROGRAMS):
        remember(appliances, "a", f"p{index}", [1.0, 100], None)
    assert "eco" not in appliances["a"]["programs"]

    for index in range(KEPT_APPLIANCES):
        remember(appliances, f"other{index}", "eco", [1.0, 100], None)
    assert "a" not in appliances
    assert len(appliances) == KEPT_APPLIANCES
