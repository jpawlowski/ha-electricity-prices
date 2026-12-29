"""Test coordinator shutdown and cache persistence."""

from unittest.mock import AsyncMock, MagicMock

import pytest

# Import at module level to avoid PLC0415
from custom_components.electricity_prices.coordinator.core import ElectricityPricesDataUpdateCoordinator

# What Home Assistant's own shutdown reads, for a coordinator that bypasses __init__
NOT_SHUT_DOWN = {"_shutdown_requested": False, "_unsub_refresh": None, "_unsub_shutdown": None}


@pytest.mark.asyncio
async def test_coordinator_shutdown_saves_cache() -> None:
    """
    Test that coordinator saves cache during shutdown.

    This ensures no data is lost when Home Assistant shuts down.
    """
    coordinator = object.__new__(ElectricityPricesDataUpdateCoordinator)
    vars(coordinator).update(NOT_SHUT_DOWN, _debounced_refresh=MagicMock())

    # Mock the _store_cache method and listener manager
    coordinator._store_cache = AsyncMock()
    mock_listener_manager = MagicMock()
    mock_listener_manager.cancel_timers = MagicMock()
    coordinator._listener_manager = mock_listener_manager
    coordinator._log = MagicMock()

    # Call shutdown
    await coordinator.async_shutdown()

    # Verify cache was saved
    coordinator._store_cache.assert_called_once()
    # Verify timers were cancelled
    mock_listener_manager.cancel_timers.assert_called_once()

    # Home Assistant calls it again after unloading: a cache removed since then must not come back
    await coordinator.async_shutdown()
    coordinator._store_cache.assert_called_once()


@pytest.mark.asyncio
async def test_coordinator_shutdown_handles_cache_error() -> None:
    """
    Test that shutdown completes even if cache save fails.

    Shutdown should be resilient and not raise exceptions.
    """
    coordinator = object.__new__(ElectricityPricesDataUpdateCoordinator)
    vars(coordinator).update(NOT_SHUT_DOWN, _debounced_refresh=MagicMock())

    # Mock _store_cache to raise an exception
    coordinator._store_cache = AsyncMock(side_effect=OSError("Disk full"))
    mock_listener_manager = MagicMock()
    mock_listener_manager.cancel_timers = MagicMock()
    coordinator._listener_manager = mock_listener_manager
    coordinator._log = MagicMock()

    # Shutdown should complete without raising
    await coordinator.async_shutdown()

    # Verify _store_cache was called (even though it raised)
    coordinator._store_cache.assert_called_once()
    # Verify timers were still cancelled despite error
    mock_listener_manager.cancel_timers.assert_called_once()
