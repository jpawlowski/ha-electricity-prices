"""Tibber's answers become what every price source delivers, and each range goes to the right query."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import HOME_DETAILS, ElectricityPricesHome
from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesContractState
from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.tibber.client import ElectricityPricesTibberClient
from custom_components.electricity_prices.api.tibber.provider import ElectricityPricesTibberProvider, parse_account

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
BOUNDARY = datetime(2026, 12, 11, 23, 0, tzinfo=UTC)  # midnight of 12 December in Berlin
HOME = ElectricityPricesHome(id="home-1", timezone="Europe/Berlin")


def _node(start: datetime, total: float | None = 0.3) -> dict[str, Any]:
    return {"startsAt": start.isoformat(), "total": total, "energy": 0.2, "tax": 0.1, "level": "CHEAP"}


def _provider() -> tuple[ElectricityPricesTibberProvider, AsyncMock, AsyncMock]:
    provider = ElectricityPricesTibberProvider(
        {"access_token": "token"}, session=Mock(), user_agent="test", now=lambda: NOW
    )
    recent = AsyncMock(return_value=[_node(BOUNDARY)])
    older = AsyncMock(return_value=[_node(BOUNDARY - timedelta(minutes=15))])
    provider._client.async_get_price_info = recent  # noqa: SLF001
    provider._client.async_get_price_info_range = older  # noqa: SLF001
    return provider, recent, older


@pytest.mark.unit
def test_account_of_the_viewer_answer(tibber_viewer: dict[str, Any]) -> None:
    """Names, currency, contract and details land in the neutral fields, with the raw answer kept beside them."""
    account = parse_account(tibber_viewer)
    [home] = account.homes

    assert (account.id, account.name) == ("user-1", "test@example.com")
    assert (home.name, home.country, home.currency) == ("Teststraße 1, Berlin", "DE", "EUR")
    assert home.contract is not None
    assert home.contract.state is ElectricityPricesContractState.RUNNING
    assert home.details["grid_company"] == "Test Grid"
    assert home.details["realtime_consumption_enabled"] is False
    assert "home_size" not in home.details
    assert home.raw == tibber_viewer["homes"][0]
    assert ElectricityPricesAccount.from_dict(account.as_dict()) == account


@pytest.mark.unit
def test_every_detail_tibber_fills_is_a_known_one() -> None:
    """Tibber knows every home detail there is an entity for."""
    assert ElectricityPricesTibberProvider.home_details == HOME_DETAILS


@pytest.mark.unit
@pytest.mark.parametrize(
    ("start", "end", "recent_called", "older_end"),
    [
        pytest.param(BOUNDARY, BOUNDARY + timedelta(days=2), True, None, id="recent"),
        pytest.param(
            BOUNDARY - timedelta(days=3), BOUNDARY - timedelta(days=1), False, BOUNDARY - timedelta(days=1), id="older"
        ),
        pytest.param(BOUNDARY - timedelta(days=3), BOUNDARY, False, BOUNDARY, id="up-to-the-boundary"),
        pytest.param(BOUNDARY - timedelta(days=1), BOUNDARY + timedelta(days=1), True, BOUNDARY, id="across"),
    ],
)
async def test_each_part_of_a_range_goes_to_its_query(
    start: datetime, end: datetime, *, recent_called: bool, older_end: datetime | None
) -> None:
    """The query for recent days serves what follows the boundary, the one for ranges what precedes it."""
    provider, recent, older = _provider()

    prices = await provider.async_get_prices(HOME, start, end)

    assert recent.await_count == int(recent_called)
    if older_end is None:
        older.assert_not_awaited()
    else:
        older.assert_awaited_once_with("home-1", start, older_end)
    assert len(prices) == int(recent_called) + int(older_end is not None)


@pytest.mark.unit
async def test_prices_carry_their_length_and_level() -> None:
    """Quarter hours since October 2025, hours before; an interval without a price is left out."""
    provider, _, older = _provider()
    hourly, quarter = datetime(2025, 9, 30, 10, 0, tzinfo=UTC), datetime(2025, 10, 2, 10, 0, tzinfo=UTC)
    older.return_value = [_node(hourly), _node(quarter), _node(quarter + timedelta(minutes=15), None)]

    prices = await provider.async_get_prices(HOME, hourly, quarter + timedelta(hours=1))

    assert [price.end - price.start for price in prices] == [timedelta(hours=1), timedelta(minutes=15)]
    assert (prices[0].total, prices[0].energy, prices[0].tax, prices[0].level) == (0.3, 0.2, 0.1, "CHEAP")


@pytest.mark.unit
async def test_an_empty_range_is_refused() -> None:
    """A range that ends before it starts is an error, not a request."""
    provider, _, _ = _provider()

    with pytest.raises(ElectricityPricesApiClientError, match="Invalid time range"):
        await provider.async_get_prices(HOME, NOW, NOW)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("today", "expected"),
    [
        pytest.param(datetime(2026, 12, 14), 192, id="usual"),
        pytest.param(datetime(2026, 10, 26), 196, id="day after the change in autumn"),
        pytest.param(datetime(2026, 10, 27), 196, id="second day after"),
        pytest.param(datetime(2026, 10, 28), 192, id="third day after"),
        pytest.param(datetime(2026, 3, 30), 188, id="day after the change in spring"),
    ],
)
async def test_recent_days_are_asked_for_in_full(today: datetime, expected: int) -> None:
    """With a fixed number, the last hour of yesterday was missing after the clocks went back."""
    client = ElectricityPricesTibberClient(access_token="token", session=Mock(), user_agent="test")
    client._api_wrapper = AsyncMock(return_value={"viewer": {}})  # noqa: SLF001 - The query is what is tested

    await client.async_get_price_info("home-1", today.replace(tzinfo=ZoneInfo("Europe/Berlin")) - timedelta(days=2))

    assert f"first:{expected}," in client._api_wrapper.await_args.kwargs["data"]["query"]  # noqa: SLF001 - See above


@pytest.mark.unit
async def test_a_range_within_the_repeated_hour_is_not_empty() -> None:
    berlin = ZoneInfo("Europe/Berlin")
    provider, _, older = _provider()

    await provider.async_get_prices(
        HOME, datetime(2026, 10, 25, 2, 30, tzinfo=berlin), datetime(2026, 10, 25, 2, 15, fold=1, tzinfo=berlin)
    )

    older.assert_awaited_once()
