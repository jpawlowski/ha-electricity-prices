"""
Fixes for the integration's repair issues.

- home_not_found: the home is gone from its account. Its fix removes the home, as
  the notice suggests (should the home come back, the notice goes by itself before that).
- Notices (currency_display_mode_changed): only to read; confirming them deletes them. They are
  "fixable" so that Home Assistant offers to confirm them: an ignored issue stays in the registry.
"""

from typing import TYPE_CHECKING

import probatio

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir

if TYPE_CHECKING:
    from homeassistant.components.repairs import RepairsFlowResult
    from homeassistant.core import HomeAssistant


class ElectricityPricesRemoveHomeFlow(RepairsFlow):
    """Confirm, then remove a home that's gone from its account."""

    def __init__(self, entry_id: str, subentry_id: str) -> None:
        """Remember which home to remove."""
        self._entry_id = entry_id
        self._subentry_id = subentry_id

    async def async_step_init(self, user_input: dict[str, str] | None = None) -> RepairsFlowResult:
        """Start with the confirmation."""
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> RepairsFlowResult:
        """Remove the home once confirmed (HA then deletes the issue); setup removes its time-travel views."""
        if user_input is not None:
            entry = self.hass.config_entries.async_get_entry(self._entry_id)
            if entry is not None and self._subentry_id in entry.subentries:
                self.hass.config_entries.async_remove_subentry(entry, self._subentry_id)
                if entry.state is ConfigEntryState.SETUP_RETRY:
                    # A loaded entry reloads by itself
                    self.hass.config_entries.async_schedule_reload(self._entry_id)
            return self.async_create_entry(data={})
        issue = ir.async_get(self.hass).async_get_issue(self.handler, self.issue_id)
        return self.async_show_form(
            step_id="confirm",
            data_schema=probatio.Schema({}),
            description_placeholders=issue.translation_placeholders if issue else None,
        )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Return the fix for an issue: removing a home that's gone, or confirming a notice."""
    if issue_id.startswith("home_not_found_") and data:
        return ElectricityPricesRemoveHomeFlow(str(data["entry_id"]), str(data["subentry_id"]))
    return ConfirmRepairFlow()
