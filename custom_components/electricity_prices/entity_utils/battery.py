"""What the battery entities and the plan_battery action show of a plan."""

from datetime import tzinfo
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.translations import get_translation

if TYPE_CHECKING:
    from custom_components.electricity_prices.logic.battery import Plan, Reason

# Numbers of a reason that are prices per kWh, which are shown in the unit of the home
_PRICES = frozenset({"price", "later_price", "price_with_losses"})


def shown_numbers(reason: Reason, factor: int) -> dict[str, float]:
    """Return the numbers of a reason, prices in the unit of the home."""
    return {
        name: round(value * factor, 4) if name in _PRICES else round(value, 3) for name, value in reason.numbers.items()
    }


def describe_plan(plan: Plan | None, factor: int, zone: tzinfo) -> dict[str, Any]:
    """Return the plan as the attributes and the action show it: a change each, and the charge expected."""
    if plan is None:
        return {"plan": [], "soc_forecast": []}
    ends = [plan.steps[change.index].start for change in plan.changes[1:]] + [plan.steps[-1].end]
    return {
        "plan": [
            {
                "start": plan.steps[change.index].start.astimezone(zone).isoformat(),
                "end": end.astimezone(zone).isoformat(),
                "state": change.state.value,
                "reason": change.reason.code,
                "numbers": shown_numbers(change.reason, factor),
            }
            for change, end in zip(plan.changes, ends, strict=True)
        ],
        "soc_forecast": [[step.start.astimezone(zone).isoformat(), round(step.soc_percent, 1)] for step in plan.steps],
    }


def reason_text(reason: Reason, factor: int, unit: str, language: str) -> str | None:
    """Return why, as a sentence in the language."""
    code = reason.code
    if code in ("cheap_charge", "kept_for_later", "sells_high") and "later_price" not in reason.numbers:
        code = f"{code}_beyond"
    text = get_translation(["battery", "reasons", code], language)
    if text is None:
        return None

    def number(value: float, digits: int) -> str:
        result = f"{value:.{digits}f}"
        return result if language == "en" else result.replace(".", ",")

    digits = 1 if factor > 1 else 3
    values = {
        name: f"{number(value * factor, digits)} {unit}"
        if name in _PRICES
        else number(value, 0 if name == "soc_percent" else 2)
        for name, value in reason.numbers.items()
    }
    return text.format(**values)


def battery_identifier(home_unique_id: str, subentry_id: str) -> tuple[str, str]:
    """Return the identifier of the device of a battery."""
    return DOMAIN, f"{home_unique_id}_{subentry_id}"
