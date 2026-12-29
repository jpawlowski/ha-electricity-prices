"""Interval Pool - Intelligent interval caching."""

from .manager import ElectricityPricesIntervalPool
from .storage import (
    INTERVAL_POOL_STORAGE_VERSION,
    async_load_pool_state,
    async_remove_pool_storage,
    async_save_pool_state,
    get_storage_key,
)

__all__ = [
    "INTERVAL_POOL_STORAGE_VERSION",
    "ElectricityPricesIntervalPool",
    "async_load_pool_state",
    "async_remove_pool_storage",
    "async_save_pool_state",
    "get_storage_key",
]
