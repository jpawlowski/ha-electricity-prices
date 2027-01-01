"""The coordinator's read-only state, as the lifecycle sensor and diagnostics read it."""

from datetime import UTC, date, datetime, timedelta
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest

from custom_components.electricity_prices.api import (
    ElectricityPricesAccount,
    ElectricityPricesHome,
    ElectricityPricesInterval,
)
from custom_components.electricity_prices.coordinator.core import ElectricityPricesDataUpdateCoordinator
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.lifecycle import ElectricityPricesLifecycle
from custom_components.electricity_prices.coordinator.price_data_manager import ElectricityPricesPriceDataManager
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from custom_components.electricity_prices.logic.subscription import PHASE_ACTIVE
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
from tests.conftest import make_home_config

_LOG = ElectricityPricesLogAdapter(logging.getLogger(__name__), "[Test]")


PRICE_UPDATE = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
USER_UPDATE = datetime(2026, 3, 1, 9, 0, tzinfo=UTC)
TIMER_RUN = datetime(2026, 3, 1, 10, 4, 37, tzinfo=UTC)
TURNOVER = datetime(2026, 3, 1, 0, 0, tzinfo=UTC)
HOME = ElectricityPricesHome(id="home1", timezone="UTC")
ACCOUNT = ElectricityPricesAccount(id="user1", name="login", homes=(HOME,))


def _time_mock() -> Mock:
    """Mock the time service; its midnights follow whatever now() is set to return."""
    time = Mock()
    time.get_local_midnight.side_effect = lambda offset_days=0: (
        time.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=offset_days)
    )
    return time


def _coordinator() -> ElectricityPricesDataUpdateCoordinator:
    coordinator = object.__new__(ElectricityPricesDataUpdateCoordinator)
    coordinator._price_data_manager = SimpleNamespace(
        last_user_update=USER_UPDATE, account=ACCOUNT, subscription_phase=PHASE_ACTIVE
    )
    coordinator.time = _time_mock()
    coordinator.time.now.return_value = TIMER_RUN
    coordinator.time.as_local.side_effect = lambda dt: dt
    coordinator.last_exception = None
    coordinator._lifecycle = ElectricityPricesLifecycle(coordinator)
    for _ in range(3):
        coordinator._lifecycle.start_fetch(PRICE_UPDATE)
        coordinator._lifecycle.end_fetch(PRICE_UPDATE, fetched=True)
    coordinator._lifecycle.record_timer_run(TIMER_RUN)
    coordinator._midnight_handler = SimpleNamespace(last_turnover_time=TURNOVER)
    coordinator._data_transformer = SimpleNamespace(has_cached_data=True)
    coordinator._period_calculator = SimpleNamespace(has_cached_periods=False)
    return coordinator


@pytest.mark.unit
def test_public_properties_mirror_internal_state() -> None:
    """Each read-only property returns the value the coordinator tracks."""
    coordinator = _coordinator()

    assert coordinator.last_successful_update == PRICE_UPDATE
    assert coordinator.last_user_update == USER_UPDATE
    assert coordinator.lifecycle.last_coordinator_update == TIMER_RUN
    assert coordinator.lifecycle.state == "fresh"
    assert coordinator.lifecycle.is_fetching is False
    assert coordinator.lifecycle.api_calls_today == 3
    assert coordinator.lifecycle.api_call_date == date(2026, 3, 1)
    assert coordinator.account is ACCOUNT
    assert coordinator.last_turnover_time == TURNOVER
    assert coordinator.transformed_data_cached is True
    assert coordinator.periods_cached is False


@pytest.mark.unit
async def test_diagnostics_lifecycle_and_cache_sections_keep_their_shape() -> None:
    """Diagnostics keep the keys and values they had when they read private attributes."""
    coordinator = MagicMock()
    real = _coordinator()
    for name in (
        "last_successful_update",
        "last_user_update",
        "lifecycle",
        "account",
        "transformed_data_cached",
        "periods_cached",
    ):
        setattr(coordinator, name, getattr(real, name))
    coordinator.data = {"priceInfo": []}
    coordinator.last_exception = None
    coordinator.home_config = make_home_config(options={})
    entry = SimpleNamespace(
        entry_id="entry1",
        version=1,
        minor_version=1,
        domain="electricity_prices",
        title="Home",
        state="loaded",
        data={"provider": "tibber", "account_id": "account-1", "account_name": "login"},
        subentries={},
        runtime_data=SimpleNamespace(
            homes={"home1": SimpleNamespace(coordinator=coordinator, subentry_id="home1")}, views={}, batteries={}
        ),
    )

    result = await async_get_config_entry_diagnostics(MagicMock(), entry)  # type: ignore[arg-type] - Test stub.

    [home] = result["homes"]
    assert home["coordinator"]["update_timestamps"] == {
        "price": PRICE_UPDATE.isoformat(),
        "user": USER_UPDATE.isoformat(),
        "last_coordinator_update": TIMER_RUN.isoformat(),
    }
    assert home["coordinator"]["lifecycle"] == {
        "state": "fresh",
        "is_fetching": False,
        "api_calls_today": 3,
        "last_api_call_date": "2026-03-01",
    }
    assert home["cache_status"] == {
        "user_data_cached": True,
        "has_price_data": True,
        "transformer_cache_valid": True,
        "period_calculator_cache_valid": False,
    }


@pytest.mark.unit
async def test_refresh_user_data_updates_the_copy_the_manager_keeps() -> None:
    """A forced refresh lands in the price data manager, which every reader and the cache go through."""
    provider = Mock()
    provider.async_get_account = AsyncMock(return_value=ACCOUNT)
    time = Mock()
    time.now.return_value = USER_UPDATE
    manager = ElectricityPricesPriceDataManager(
        provider_name="Tibber",
        provider=provider,
        store=Mock(),
        log=_LOG,
        user_update_interval=timedelta(days=1),
        time=time,
        home_id="home1",
        interval_pool=Mock(),
    )
    coordinator = object.__new__(ElectricityPricesDataUpdateCoordinator)
    coordinator._price_data_manager = manager
    coordinator._log = _LOG
    coordinator.time = time
    coordinator._store_cache = AsyncMock()

    assert await coordinator.refresh_user_data() is True

    assert manager.account is ACCOUNT
    assert coordinator.account is ACCOUNT
    assert coordinator.last_user_update == USER_UPDATE
    coordinator._store_cache.assert_awaited_once()


@pytest.mark.unit
async def test_get_intervals_fetches_with_the_pools_provider_and_the_managers_home() -> None:
    """A range request needs neither source nor home from the caller: the pool and its owner hold both."""
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    quarters = [start + timedelta(minutes=15 * step) for step in range(4)]
    provider = Mock()
    provider.async_get_prices = AsyncMock(
        return_value=[
            ElectricityPricesInterval(start=quarter, end=quarter + timedelta(minutes=15), total=0.2)
            for quarter in quarters
        ]
    )
    pool = ElectricityPricesIntervalPool(home_id="home1", provider=provider)
    manager = ElectricityPricesPriceDataManager(
        provider_name="Tibber",
        provider=Mock(),
        store=Mock(),
        log=_LOG,
        user_update_interval=timedelta(days=1),
        time=Mock(),
        home_id="home1",
        interval_pool=pool,
    )
    manager._account = ACCOUNT  # noqa: SLF001 - The manager has no setter; a refresh would need the API.
    coordinator = object.__new__(ElectricityPricesDataUpdateCoordinator)
    coordinator.hass = Mock()
    coordinator.interval_pool = pool
    coordinator.home_config = make_home_config()

    intervals, api_called = await coordinator.async_get_intervals(start, start + timedelta(hours=1))

    assert api_called is True
    assert [interval["startsAt"] for interval in intervals] == [quarter.isoformat() for quarter in quarters]
    provider.async_get_prices.assert_awaited_once()
    assert provider.async_get_prices.await_args.args[0] is HOME
