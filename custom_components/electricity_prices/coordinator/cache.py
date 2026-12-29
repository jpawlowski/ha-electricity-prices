"""
Cache management for coordinator persistent storage.

This module handles persistent storage for the coordinator, storing:
- account: Account/home metadata (required, refreshed daily)
- Timestamps for cache validation and lifecycle tracking

**Storage Architecture:**

There are TWO persistent storage files per home and per time-travel view:

1. `electricity_prices.{entry_id}_{subentry_id}` (this module)
   - account: Account info, home metadata, timezone, currency
   - Timestamps: last_user_update, last_midnight_check

2. `electricity_prices.interval_pool.{entry_id}_{subentry_id}` (coordinator/interval_pool/storage.py)
   - Intervals: Deduplicated quarter-hourly price data (source of truth)
   - Fetch metadata: When each interval was fetched
   - Protected range: Which intervals to keep during cleanup

**Single Source of Truth:**
Price intervals are ONLY stored in IntervalPool. This cache stores only
user metadata and timestamps. The IntervalPool handles all price data
fetching, caching, and persistence independently.
"""

import logging
from typing import TYPE_CHECKING, Any, NamedTuple

from custom_components.electricity_prices.api import ElectricityPricesAccount

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
    from homeassistant.helpers.storage import Store

    from .time_service import ElectricityPricesTimeService

_LOGGER = logging.getLogger(__name__)


class ElectricityPricesCacheData(NamedTuple):
    """Cache data structure for user metadata (price data is in IntervalPool)."""

    account: ElectricityPricesAccount | None
    last_user_update: datetime | None
    last_midnight_check: datetime | None


def _restore_account(
    stored: dict[str, Any] | None, log: ElectricityPricesLogAdapter
) -> ElectricityPricesAccount | None:
    """Return the stored account, or None if there is none or it cannot be read."""
    if not stored:
        return None
    try:
        return ElectricityPricesAccount.from_dict(stored)
    except (AttributeError, KeyError, TypeError, ValueError) as ex:
        log.warning("Stored account cannot be read, fetching it again: %s", type(ex).__name__)
        return None


async def load_cache(
    store: Store,
    log: ElectricityPricesLogAdapter,
    *,
    time: ElectricityPricesTimeService,
) -> ElectricityPricesCacheData:
    """Load the cached account from storage (price data is in IntervalPool)."""
    log = log.for_logger(_LOGGER)
    try:
        stored = await store.async_load()
        if stored:
            account = _restore_account(stored.get("account"), log)

            # Restore timestamps
            last_user_update = None
            last_midnight_check = None

            if last_user_update_str := stored.get("last_user_update"):
                last_user_update = time.parse_datetime(last_user_update_str)
            if last_midnight_check_str := stored.get("last_midnight_check"):
                last_midnight_check = time.parse_datetime(last_midnight_check_str)

            log.debug("Cache loaded successfully")
            return ElectricityPricesCacheData(
                account=account,
                last_user_update=last_user_update,
                last_midnight_check=last_midnight_check,
            )

        log.debug("No cache found, will fetch fresh data")
    except OSError as ex:
        log.warning("Failed to load cache: %s", ex)

    return ElectricityPricesCacheData(
        account=None,
        last_user_update=None,
        last_midnight_check=None,
    )


async def save_cache(
    store: Store,
    cache_data: ElectricityPricesCacheData,
    log: ElectricityPricesLogAdapter,
) -> None:
    """Store cache data (user metadata only, price data is in IntervalPool)."""
    log = log.for_logger(_LOGGER)
    data = {
        "account": cache_data.account.as_dict() if cache_data.account else None,
        "last_user_update": (cache_data.last_user_update.isoformat() if cache_data.last_user_update else None),
        "last_midnight_check": (cache_data.last_midnight_check.isoformat() if cache_data.last_midnight_check else None),
    }

    try:
        await store.async_save(data)
        log.debug("Cache stored successfully")
    except OSError:
        log.exception("Failed to store cache")
