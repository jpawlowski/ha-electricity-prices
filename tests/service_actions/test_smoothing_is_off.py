"""Smoothing is a choice: without it every search goes by the real prices."""

from pathlib import Path
from typing import Any

import pytest

from custom_components.electricity_prices.service_actions import (
    find_cheapest_block,
    find_cheapest_hours,
    find_cheapest_schedule,
    plan_charging,
)
from homeassistant.util.yaml import load_yaml_dict

pytestmark = pytest.mark.unit

SERVICES = Path(__file__).parents[2] / "custom_components/electricity_prices/services.yaml"


def _defaults(schema: Any) -> list[Any]:
    """Return the default of every `smooth_outliers` of a schema."""
    fields = schema.schema if hasattr(schema, "schema") else schema
    return [key.default() for key in fields if str(key) == "smooth_outliers"]


@pytest.mark.parametrize(
    "schema",
    [
        pytest.param(find_cheapest_block.FIND_CHEAPEST_BLOCK_SERVICE_SCHEMA, id="block"),
        pytest.param(find_cheapest_hours.FIND_CHEAPEST_HOURS_SERVICE_SCHEMA, id="hours"),
        pytest.param(find_cheapest_schedule.FIND_CHEAPEST_SCHEDULE_SERVICE_SCHEMA, id="schedule"),
        pytest.param(plan_charging.PLAN_CHARGING_SERVICE_SCHEMA, id="charging"),
    ],
)
def test_the_actions_do_not_smooth_unless_asked(schema: Any) -> None:
    assert _defaults(schema) == [False]


def test_the_action_forms_start_with_smoothing_off() -> None:
    defaults = [
        field["default"]
        for action in load_yaml_dict(str(SERVICES)).values()
        for section in (action.get("fields") or {}).values()
        for name, field in (section.get("fields") or {}).items()
        if name == "smooth_outliers"
    ]

    assert defaults == [False] * 6
