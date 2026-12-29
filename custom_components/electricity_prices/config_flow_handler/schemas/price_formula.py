"""Schema for the price components a household adds to the exchange price."""

from collections.abc import Mapping
from typing import Any

import probatio

from custom_components.electricity_prices.logic.price.formula import QUARTERS
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

SECTION_COMPONENTS = "components"
SECTION_WINDOWS = "grid_fee_windows"

AMOUNTS = ("surcharge", "grid_fee", "low_grid_fee", "high_grid_fee")
"""The fields entered in the display unit and stored in the base unit of the currency."""


def get_price_formula_schema(formula: Mapping[str, Any], *, display_factor: int, price_unit: str) -> probatio.Schema:
    """
    Return the form, with the amounts in the display unit.

    Args:
        formula: The stored price components, with amounts in the base unit.
        display_factor: How many display units one base unit has.
        price_unit: The display unit per kWh.

    """

    def amount(key: str) -> tuple[probatio.Optional, NumberSelector]:
        value = round(float(formula.get(key) or 0) * display_factor, 6)
        config = NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any", unit_of_measurement=price_unit)
        return probatio.Optional(key, default=value), NumberSelector(config)

    def percentage(key: str, minimum: float, maximum: float) -> tuple[probatio.Optional, NumberSelector]:
        return probatio.Optional(key, default=float(formula.get(key) or 0)), NumberSelector(
            NumberSelectorConfig(
                min=minimum, max=maximum, step=0.01, mode=NumberSelectorMode.BOX, unit_of_measurement="%"
            )
        )

    def windows(key: str) -> tuple[probatio.Optional, TextSelector]:
        # Not a default: an emptied list would fall back to it
        stored = {"suggested_value": list(formula.get(key) or [])}
        return probatio.Optional(key, description=stored), TextSelector(TextSelectorConfig(multiple=True))

    quarters = SelectSelector(
        SelectSelectorConfig(
            options=[str(quarter) for quarter in QUARTERS],
            multiple=True,
            mode=SelectSelectorMode.LIST,
            translation_key="grid_fee_quarters",
        )
    )
    stored_quarters = [str(quarter) for quarter in formula.get("quarters") or QUARTERS]
    return probatio.Schema(
        {
            probatio.Required(SECTION_COMPONENTS): section(
                probatio.Schema(
                    dict(
                        (
                            percentage("markup_percent", -50, 100),
                            amount("surcharge"),
                            amount("grid_fee"),
                            percentage("vat_percent", 0, 50),
                        )
                    )
                ),
                {"collapsed": False},
            ),
            probatio.Required(SECTION_WINDOWS): section(
                probatio.Schema(
                    {
                        **dict(
                            (
                                amount("low_grid_fee"),
                                windows("low_windows"),
                                amount("high_grid_fee"),
                                windows("high_windows"),
                            )
                        ),
                        probatio.Optional("quarters", default=stored_quarters): quarters,
                    }
                ),
                {"collapsed": not (formula.get("low_windows") or formula.get("high_windows"))},
            ),
        }
    )
