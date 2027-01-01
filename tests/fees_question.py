"""Answer the question for fees and taxes that ends every setup of a home with bare prices."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_GRID_COMPONENTS,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_SUPPLIER_COMPONENTS,
    CONF_TAX_COMPONENTS,
    FEES_LATER,
)
from homeassistant.data_entry_flow import FlowResultType

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def answer_fees(manager: Any, result: Any, choice: str = "fees_bare") -> dict[str, Any]:
    """Pick the choice for every home the flow asks about, and return what comes after: by default the bare price."""
    while result["type"] is FlowResultType.MENU and result["step_id"] == "fees":
        result = await manager.async_configure(result["flow_id"], {"next_step_id": choice})
    return dict(result)


async def enter_components(
    hass: HomeAssistant,
    entry: ConfigEntry,
    *,
    supplier: list[dict[str, Any]] | None = None,
    grid: list[dict[str, Any]] | None = None,
    taxes: list[dict[str, Any]] | None = None,
    hourly: bool = False,
) -> None:
    """Save what the only home of an entry pays, without the official taxes, and wait for the prices."""
    [home] = [subentry for subentry in entry.subentries.values() if subentry.subentry_type == "home"]
    options = {
        **home.data[CONF_OPTIONS],
        CONF_SUPPLIER_COMPONENTS: supplier or [],
        CONF_GRID_COMPONENTS: grid or [],
        CONF_TAX_COMPONENTS: taxes or [],
        CONF_AUTOMATIC_TAXES: False,
        CONF_HOURLY_BILLING: hourly,
        CONF_FEES_ANSWER: FEES_LATER,
    }
    hass.config_entries.async_update_subentry(entry, home, data={**home.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()
