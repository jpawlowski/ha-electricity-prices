"""Options flow for electricity_prices: what applies to the whole integration, not to one home."""

from typing import Any

from custom_components.electricity_prices.utils.blueprints import async_apply_selection, async_load_selection
from homeassistant.config_entries import ConfigFlowResult, OptionsFlow

from .schemas import get_blueprints_schema


class ElectricityPricesOptionsFlowHandler(OptionsFlow):
    """Select the appliance blueprints. The settings of a home are in its own flow (see home_flow.py)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Select which appliance blueprints the integration installs."""
        if user_input is not None:
            await async_apply_selection(self.hass, user_input.get("blueprints", []))
            return self.async_create_entry(data=dict(self.config_entry.options))

        return self.async_show_form(
            step_id="init",
            data_schema=get_blueprints_schema(await async_load_selection(self.hass)),
        )
