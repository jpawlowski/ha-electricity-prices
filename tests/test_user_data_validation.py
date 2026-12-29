"""
Test user data validation and currency extraction.

This test covers issue #60 where the Tibber API can temporarily return
incomplete or invalid data during maintenance or cache refresh periods.

The issue manifested when:
1. User updated integration while Tibber API was returning incomplete data
2. Integration accepted and cached the incomplete data
3. Next access crashed or used wrong currency (EUR fallback)
4. Next day at 13:02, user_data refreshed (24h interval) with correct data
5. Issue "fixed itself" because cache was updated with valid data

The fix implements data validation that:
- Rejects incomplete user data from API
- Keeps existing cached data when validation fails
- Only accepts data with complete home info (timezone, currency if subscription exists)
- Raises exception if currency cannot be determined (no silent EUR fallback)
"""

from datetime import timedelta
import logging
from typing import Any
from unittest.mock import Mock

import pytest

from custom_components.electricity_prices.api.account import ElectricityPricesAccount
from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.tibber.helpers import flatten_price_info
from custom_components.electricity_prices.api.tibber.provider import parse_account
from custom_components.electricity_prices.coordinator.price_data_manager import ElectricityPricesPriceDataManager
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter

_LOG = ElectricityPricesLogAdapter(logging.getLogger(__name__), "[Test]")
HOME_ID = "home-123"


def _account(**home: Any) -> ElectricityPricesAccount:
    """Return the account Tibber's answer with one home, as given, becomes."""
    return parse_account({"userId": "user", "homes": [{"id": HOME_ID, "timeZone": "Europe/Berlin", **home}]})


def _running(price_info: dict[str, Any] | None) -> dict[str, Any]:
    """Return a running subscription with the priceInfo given."""
    return {"status": "running", "validFrom": "2024-01-01T00:00:00+01:00", "priceInfo": price_info}


def _manager(account: ElectricityPricesAccount | None = None) -> ElectricityPricesPriceDataManager:
    manager = ElectricityPricesPriceDataManager(
        provider_name="Tibber",
        provider=Mock(),
        store=Mock(),
        log=_LOG,
        user_update_interval=timedelta(days=1),
        time=Mock(),
        home_id=HOME_ID,
        interval_pool=Mock(),
    )
    manager._account = account  # noqa: SLF001
    return manager


EUR = _running({"current": {"currency": "EUR"}})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("account", "valid"),
    [
        pytest.param(_account(currentSubscription=EUR), True, id="complete"),
        pytest.param(_account(currentSubscription=EUR, timeZone=None), False, id="no-timezone"),
        pytest.param(_account(currentSubscription=EUR, id="other-home"), False, id="home-missing"),
        pytest.param(_account(currentSubscription=None), False, id="no-subscription"),
        pytest.param(_account(currentSubscription=_running(None)), False, id="no-price-info"),
        pytest.param(_account(currentSubscription=_running({"current": None})), False, id="no-current-price"),
        pytest.param(_account(currentSubscription=_running({"current": {"currency": None}})), False, id="no-currency"),
    ],
)
def test_only_a_complete_answer_passes_validation(account: ElectricityPricesAccount, *, valid: bool) -> None:
    """An answer lacking the home, its time zone or its currency is not cached over a usable copy."""
    assert _manager()._validate_user_data(account) is valid  # noqa: SLF001


@pytest.mark.unit
@pytest.mark.parametrize(
    "account",
    [pytest.param(None, id="nothing-cached"), pytest.param(_account(currentSubscription=None), id="no-subscription")],
)
def test_currency_is_never_guessed(account: ElectricityPricesAccount | None) -> None:
    """Without a known currency the manager raises instead of falling back to EUR."""
    with pytest.raises(ElectricityPricesApiClientError, match="has no active subscription"):
        _manager(account)._get_currency()  # noqa: SLF001


@pytest.mark.unit
def test_currency_comes_from_the_current_price() -> None:
    """The currency of the home's prices is used."""
    account = _account(currentSubscription=_running({"current": {"currency": "NOK"}}))
    assert _manager(account)._get_currency() == "NOK"  # noqa: SLF001


@pytest.mark.unit
def test_flatten_price_info_with_none_priceinfo() -> None:
    """Test that flatten_price_info handles None priceInfo gracefully."""
    subscription = {
        "priceInfoRange": {
            "edges": [
                {"node": {"startsAt": "2025-12-10T00:00:00", "total": 0.25, "level": "NORMAL"}},
            ]
        },
        "priceInfo": None,  # ← Key exists but value is None
    }

    # Should not crash, should return only historical prices
    result = flatten_price_info(subscription)
    assert len(result) == 1
    assert result[0]["total"] == 0.25


@pytest.mark.unit
def test_flatten_price_info_with_none_today() -> None:
    """Test that flatten_price_info handles None today gracefully."""
    subscription = {
        "priceInfoRange": {"edges": []},
        "priceInfo": {
            "today": None,  # ← Key exists but value is None
            "tomorrow": [
                {"startsAt": "2025-12-13T00:00:00", "total": 0.30, "level": "NORMAL"},
            ],
        },
    }

    # Should not crash, should return only tomorrow prices
    result = flatten_price_info(subscription)
    assert len(result) == 1
    assert result[0]["total"] == 0.30


@pytest.mark.unit
def test_flatten_price_info_with_all_none() -> None:
    """Test that flatten_price_info handles all None values gracefully."""
    subscription = {
        "priceInfoRange": None,
        "priceInfo": None,
    }

    # Should not crash, should return empty list
    result = flatten_price_info(subscription)
    assert result == []
