"""
Repair issue management for Electricity Prices integration.

This module handles creation and cleanup of repair issues that notify users
about problems requiring attention in the Home Assistant UI.

Repair Types:
1. Tomorrow Data Missing - Warns when tomorrow's price data is unavailable after 18:00
2. Persistent Rate Limits - Warns when API rate limiting persists after multiple errors
3. Home Not Found - Warns when a home no longer exists in its account
4. API Outage - Warns when the API has been unreachable for a prolonged period (time-based)
"""

from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.time import as_utc
from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Repair issue tracking thresholds
TOMORROW_DATA_WARNING_HOUR = 18  # Warn after 18:00 if tomorrow data missing
RATE_LIMIT_WARNING_THRESHOLD = 3  # Warn after 3 consecutive rate limit errors

# How long the integration silently cushions an API outage (serving cached data
# or hard-failing) before surfacing a repair issue. The cushioning itself is
# unbounded: as long as cached data covers the current interval, sensors keep
# working across every update cycle. This delay only governs WHEN we inform the
# user about a prolonged outage, independent of the update interval or how often
# the API was retried.
OUTAGE_REPAIR_DELAY = timedelta(hours=2)


def rejected_issue_id(entry_id: str) -> str:
    """Return the ID of the issue of an entry whose service rejects its credentials."""
    return f"token_rejected_{entry_id}"


@callback
def async_set_rejected_issue(hass: HomeAssistant, entry_id: str, service: str, rejected: bool) -> None:
    """
    Ask for new credentials of a service that rejects them without a reauthentication, or take the question back.

    Args:
        hass: Home Assistant instance
        entry_id: Config entry ID of the price source
        service: Name of the service
        rejected: Whether it rejects its credentials

    """
    issue_id = rejected_issue_id(entry_id)
    registry = ir.async_get(hass)
    if not rejected:
        if registry.async_get_issue(DOMAIN, issue_id):
            ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    if (issue := registry.async_get_issue(DOMAIN, issue_id)) is None or not issue.active:
        _LOGGER.warning("%s rejects its credentials - creating repair issue", service)
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="service_token_rejected",
            translation_placeholders={"service": service},
        )


class ElectricityPricesRepairManager:
    """Manage repair issues for Electricity Prices integration."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        subentry_id: str,
        home_name: str,
        provider_name: str,
        log: ElectricityPricesLogAdapter,
        *,
        enabled: bool = True,
    ) -> None:
        """
        Initialize repair manager.

        Args:
            hass: Home Assistant instance
            entry_id: Config entry ID of the account
            subentry_id: Subentry ID of the home; every home has issues of its own
            home_name: Display name of the home (for user-friendly messages)
            provider_name: Name of the price source the home belongs to
            log: Logger carrying the prefix of the home, which never names it
            enabled: When False every method is a no-op. The data problems of a
                time-travel view are those of its home, whose coordinator
                reports them.

        """
        self._hass = hass
        self._entry_id = entry_id
        self._subentry_id = subentry_id
        self._home_name = home_name
        self._provider_name = provider_name
        self._log = log.for_logger(_LOGGER)
        self._enabled = enabled

        # Track consecutive rate limit errors
        self._rate_limit_error_count = 0

        # Track when an ongoing API outage started (None = no active outage).
        # Set on the first failed/degraded update, cleared on a genuine success.
        self._outage_since: datetime | None = None

    def _issue_id(self, key: str) -> str:
        """Return the ID of the home's issue of a kind."""
        return f"{key}_{self._entry_id}_{self._subentry_id}"

    def _create_issue(self, key: str, **kwargs: Any) -> None:
        """Create an issue that Home Assistant deletes with the home, unless the home was removed just now."""
        entry = self._hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or self._subentry_id not in entry.subentries:
            return
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            self._issue_id(key),
            config_entry_id=self._entry_id,
            config_subentry_id=self._subentry_id,
            translation_key=key,
            **kwargs,
        )

    def _issue(self, key: str) -> ir.IssueEntry | None:
        """Return the stored issue; a restart leaves it inactive until it is created again."""
        return ir.async_get(self._hass).async_get_issue(DOMAIN, self._issue_id(key))

    def _shown(self, key: str) -> bool:
        """Return whether the issue was created since the last restart; creating it again keeps an "ignore"."""
        return (issue := self._issue(key)) is not None and issue.active

    def _stored(self, key: str) -> bool:
        """Return whether there is an issue to delete, also one an earlier run left behind."""
        return self._issue(key) is not None

    async def check_tomorrow_data_availability(
        self,
        has_tomorrow_data: bool,
        current_time: datetime,
    ) -> None:
        """
        Check if tomorrow data is available and create/clear repair as needed.

        Creates repair if:
        - Current hour >= 18:00 (after expected data availability)
        - Tomorrow's data is missing

        Clears repair if:
        - Tomorrow's data is now available

        Args:
            has_tomorrow_data: Whether tomorrow's data is available
            current_time: Current local datetime for hour check

        """
        if not self._enabled:
            return
        should_warn = current_time.hour >= TOMORROW_DATA_WARNING_HOUR and not has_tomorrow_data

        if should_warn and not self._shown("tomorrow_data_missing"):
            await self._create_tomorrow_data_repair()
        elif not should_warn and self._stored("tomorrow_data_missing"):
            await self._clear_tomorrow_data_repair()

    async def track_rate_limit_error(self) -> None:
        """
        Track rate limit error and create repair if threshold exceeded.

        Increments rate limit error counter and creates repair issue
        if threshold (3 consecutive errors) is reached.
        """
        if not self._enabled:
            return
        self._rate_limit_error_count += 1

        if self._rate_limit_error_count >= RATE_LIMIT_WARNING_THRESHOLD and not self._shown("rate_limit_exceeded"):
            await self._create_rate_limit_repair()

    async def clear_rate_limit_tracking(self) -> None:
        """
        Clear rate limit error tracking after successful API call.

        Resets counter and clears any active repair issue.
        """
        if not self._enabled:
            return
        self._rate_limit_error_count = min(self._rate_limit_error_count, 0)

        if self._stored("rate_limit_exceeded"):
            await self._clear_rate_limit_repair()

    async def track_api_failure(self, current_time: datetime) -> None:
        """
        Track an ongoing API outage and surface a repair after a prolonged period.

        Call this on every update cycle where the integration could NOT fetch fresh
        data - whether it served cached data as a fallback (degraded) or failed
        outright (no cache). The first such call records the outage start time; once
        the outage has lasted longer than ``OUTAGE_REPAIR_DELAY`` a repair issue is
        created. This is time-based (not retry/cycle-count based) so it reflects the
        real outage duration regardless of the update interval.

        Args:
            current_time: Current time of this update cycle.

        """
        if not self._enabled:
            return
        if self._outage_since is None:
            self._outage_since = current_time

        outage_duration = as_utc(current_time) - as_utc(self._outage_since)
        if outage_duration >= OUTAGE_REPAIR_DELAY and not self._shown("api_outage"):
            await self._create_outage_repair()

    async def clear_api_failure_tracking(self) -> None:
        """
        Clear outage tracking after a genuinely successful API fetch.

        Resets the outage start time and clears any active outage repair. Call this
        only when fresh data was actually received (NOT when serving cached data as
        a fallback, which still counts as an ongoing outage).
        """
        if not self._enabled:
            return
        self._outage_since = None

        if self._stored("api_outage"):
            await self._clear_outage_repair()

    async def create_home_not_found_repair(self) -> None:
        """
        Create repair for home no longer found in its account.

        This indicates the home was deleted from the user's account
        but is still set up in Home Assistant.
        """
        if not self._enabled:
            return
        if self._shown("home_not_found"):
            return

        self._log.warning(
            "Home not found in the account - creating repair issue",
        )

        self._create_issue(
            "home_not_found",
            # Its fix (repairs.py) removes the home, as the notice suggests
            is_fixable=True,
            severity=ir.IssueSeverity.ERROR,
            translation_placeholders={
                "home_name": self._home_name,
                "provider": self._provider_name,
            },
            data={"entry_id": self._entry_id, "subentry_id": self._subentry_id},
        )

    async def clear_home_not_found_repair(self) -> None:
        """Clear home not found repair (home is available again or entry removed)."""
        if not self._enabled:
            return
        if not self._stored("home_not_found"):
            return

        self._log.debug("Clearing home not found repair")

        ir.async_delete_issue(
            self._hass,
            DOMAIN,
            self._issue_id("home_not_found"),
        )

    async def _create_tomorrow_data_repair(self) -> None:
        """Create repair issue for missing tomorrow data."""
        self._log.warning(
            "Tomorrow's price data missing after %d:00 - creating repair issue",
            TOMORROW_DATA_WARNING_HOUR,
        )

        self._create_issue(
            "tomorrow_data_missing",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_placeholders={
                "home_name": self._home_name,
                "provider": self._provider_name,
                "warning_hour": str(TOMORROW_DATA_WARNING_HOUR),
            },
        )

    async def _clear_tomorrow_data_repair(self) -> None:
        """Clear tomorrow data repair issue."""
        self._log.debug("Tomorrow's data now available - clearing repair issue")

        ir.async_delete_issue(
            self._hass,
            DOMAIN,
            self._issue_id("tomorrow_data_missing"),
        )

    async def _create_rate_limit_repair(self) -> None:
        """Create repair issue for persistent rate limiting."""
        self._log.warning(
            "Persistent API rate limiting detected (%d consecutive errors) - creating repair issue",
            self._rate_limit_error_count,
        )

        self._create_issue(
            "rate_limit_exceeded",
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_placeholders={
                "home_name": self._home_name,
                "provider": self._provider_name,
                "error_count": str(self._rate_limit_error_count),
            },
        )

    async def _clear_rate_limit_repair(self) -> None:
        """Clear rate limit repair issue."""
        self._log.debug("Rate limiting resolved - clearing repair issue")

        ir.async_delete_issue(
            self._hass,
            DOMAIN,
            self._issue_id("rate_limit_exceeded"),
        )

    async def _create_outage_repair(self) -> None:
        """Create repair issue for a prolonged API outage."""
        since = self._outage_since.isoformat(timespec="minutes") if self._outage_since else "unknown"
        self._log.warning(
            "Prolonged API outage (no fresh data since %s) - creating repair issue",
            since,
        )

        self._create_issue(
            "api_outage",
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_placeholders={
                "home_name": self._home_name,
                "provider": self._provider_name,
                "since": since,
            },
        )

    async def _clear_outage_repair(self) -> None:
        """Clear API outage repair issue."""
        self._log.debug("API reachable again - clearing outage repair issue")

        ir.async_delete_issue(
            self._hass,
            DOMAIN,
            self._issue_id("api_outage"),
        )
