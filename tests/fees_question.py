"""Answer the question for fees and taxes that ends every setup of a home with bare prices."""

from typing import Any

from homeassistant.data_entry_flow import FlowResultType


async def answer_fees(manager: Any, result: Any, choice: str = "fees_later") -> dict[str, Any]:
    """Pick the choice for every home the flow asks about, and return what comes after."""
    while result["type"] is FlowResultType.MENU and result["step_id"] == "fees":
        result = await manager.async_configure(result["flow_id"], {"next_step_id": choice})
    return dict(result)
