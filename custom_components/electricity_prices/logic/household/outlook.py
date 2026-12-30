"""Putting the consumption and the sun together, with what to use where one of them is unknown."""

from collections.abc import Sequence
from datetime import datetime, tzinfo

from .consumption import ConsumptionProfile
from .model import Household, Origin, Part, Problem, ProblemKind
from .solar import SolarForecast, combine_forecasts

_QUARTERS = 4


def build_household(
    starts: Sequence[datetime],
    zone: tzinfo,
    *,
    profile: ConsumptionProfile | None = None,
    fixed_consumption_w: float | None = None,
    forecasts: Sequence[SolarForecast] = (),
    problems: Sequence[Problem] = (),
    has_battery: bool = False,
) -> Household:
    """
    Return the outlook for these quarter hours.

    Args:
        starts: The quarter hours in UTC, one after the other.
        zone: The time zone of the house.
        profile: An ordinary day of the house, if it is known.
        fixed_consumption_w: What the user says the house consumes on average, for when it is not.
        forecasts: The forecasts of its sun.
        problems: What was noticed while reading all this.
        has_battery: Whether the house has a battery.

    """
    found = [*problems, *(profile.problems if profile is not None else ())]
    if profile:
        consumption = Part(Origin.MEASURED, tuple(profile.at(start, zone) / _QUARTERS for start in starts))
    elif fixed_consumption_w is not None:
        consumption = Part(Origin.FIXED, (fixed_consumption_w / 1000 / _QUARTERS,) * len(starts))
    else:
        consumption = Part(Origin.NOTHING, (0.0,) * len(starts))

    sun = combine_forecasts(forecasts, starts)
    if sun.known_until is not None and starts and sun.known_until <= starts[-1]:
        found.append(Problem(ProblemKind.FORECAST_ENDS_EARLY))
    return Household(
        starts=tuple(starts),
        consumption=consumption,
        sun=Part(Origin.FORECAST if forecasts else Origin.NOTHING, sun.kwh),
        problems=tuple(dict.fromkeys(found)),
        sun_known_until=sun.known_until,
        has_battery=has_battery,
    )
