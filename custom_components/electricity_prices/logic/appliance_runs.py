"""
What the last runs of an appliance say about its next one.

A run is `[energy in kWh, duration in minutes]`. An appliance is
`{"type": str | None, "programs": {program: [run, ...]}}`, its programs and runs in the order they were last used.
"""

from statistics import median
from typing import Any

Run = list[float]

KEPT_RUNS = 10
KEPT_PROGRAMS = 20
KEPT_APPLIANCES = 20

# What a run of a household appliance on one socket can be
MIN_MINUTES, MAX_MINUTES = 5, 12 * 60
MIN_KWH, MAX_KWH = 0.01, 15.0
MAX_KW = 4.0

# A run that lasted less than this share of the usual one was broken off
CANCELLED_SHARE = 0.5

# Energy in kWh and minutes where nothing was recorded; sources in docs/user/docs/appliance-runs-actions.md
TYPICAL = {
    "washing_machine": (0.6, 180),
    "dryer": (1.4, 150),
    "dishwasher": (0.8, 180),
}


def implausible(energy_kwh: float, minutes: float) -> str | None:
    """Return why a run cannot be one, or None."""
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        return "implausible_duration"
    if not MIN_KWH <= energy_kwh <= MAX_KWH or energy_kwh / (minutes / 60) > MAX_KW:
        return "implausible_energy"
    return None


def completed(runs: list[Run], typical_minutes: int | None = None) -> list[Run]:
    """
    Return the runs that were not broken off, told by their duration against the usual one.

    The usual one is the median. Two runs have none: where one is far shorter than the other, the one nearer the
    typical duration of the kind of appliance counts. A single run is taken as it is.
    """
    if len(runs) > 2:
        least = median(minutes for _, minutes in runs) * CANCELLED_SHARE
        return [run for run in runs if run[1] >= least]
    if len(runs) == 2 and typical_minutes:
        shorter, longer = sorted(minutes for _, minutes in runs)
        if shorter < longer * CANCELLED_SHARE:
            return [min(runs, key=lambda run: abs(run[1] - typical_minutes))]
    return list(runs)


def remember(appliances: dict[str, Any], key: str, program: str, run: Run, appliance_type: str | None) -> int:
    """Add a run, let the oldest make room, and return how many runs the program now has."""
    appliance = appliances.pop(key, None) or {"type": None, "programs": {}}
    appliances[key] = appliance
    appliance["type"] = appliance_type or appliance["type"]
    programs = appliance["programs"]
    runs = programs.pop(program, [])
    programs[program] = [*runs, run][-KEPT_RUNS:]
    while len(programs) > KEPT_PROGRAMS:
        del programs[next(iter(programs))]
    while len(appliances) > KEPT_APPLIANCES:
        del appliances[next(iter(appliances))]
    return len(programs[program])


def estimate(appliance: dict[str, Any] | None, program: str, appliance_type: str | None) -> dict[str, Any]:
    """
    Return the energy and duration to expect, and where they are from.

    This program first, then the other programs of the appliance, then what is usual for its kind.
    """
    programs: dict[str, list[Run]] = appliance["programs"] if appliance else {}
    kind = appliance_type or (appliance["type"] if appliance else None)
    usual = TYPICAL.get(kind or "")
    typical_minutes = usual[1] if usual else None
    source = "program"
    runs = completed(programs.get(program, []), typical_minutes) if program else []
    if not runs:
        source = "appliance"
        # Runs without a program may be of any: a quick one among them is not a broken one
        runs = [run for name, each in programs.items() for run in (completed(each, typical_minutes) if name else each)]
    if runs:
        return {
            "energy_kwh": round(median(energy for energy, _ in runs), 3),
            "duration_minutes": round(median(minutes for _, minutes in runs)),
            "source": source,
            "runs": len(runs),
        }
    return {
        "energy_kwh": usual[0] if usual else None,
        "duration_minutes": usual[1] if usual else None,
        "source": "typical" if usual else "none",
        "runs": 0,
    }
