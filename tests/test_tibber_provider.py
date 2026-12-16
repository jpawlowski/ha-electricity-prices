"""Tests for what Tibber's answers become."""

import base64
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus
from itertools import pairwise
from typing import Any

import pytest

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesTibberProvider,
)
from custom_components.electricity_prices.api.tibber.client import DEFAULT_RETRY_AFTER
from custom_components.electricity_prices.coordinator.channel_data import midnight
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .tibber import BERLIN, HOME_ID, NOW, FakeTibber, home


@pytest.fixture
def provider(hass: HomeAssistant, tibber: FakeTibber) -> ElectricityPricesTibberProvider:
    """Return a provider that talks to the stand-in."""
    return ElectricityPricesTibberProvider(async_get_clientsession(hass), "test-token", "test")


async def _prices(provider: ElectricityPricesTibberProvider, now: datetime = NOW) -> list[Any]:
    return await provider.async_get_prices(HOME_ID, midnight(now, BERLIN, -2), midnight(now, BERLIN, 2))


async def test_overlapping_parts_become_one_series(
    provider: ElectricityPricesTibberProvider, tibber: FakeTibber
) -> None:
    """History, today and tomorrow join without a gap or a duplicate, and keep Tibber's own split and level."""
    tibber.tomorrow_published = True

    prices = await _prices(provider)

    assert len(prices) == 4 * 96
    assert all(one.end == two.start for one, two in pairwise(prices))
    assert prices[0].start == datetime(2026, 12, 6, 23, tzinfo=UTC)
    assert (prices[0].currency, prices[0].provider_level) == ("EUR", "CHEAP")
    assert prices[0].energy == prices[0].tax == pytest.approx(prices[0].total / 2, abs=1e-4)


@pytest.mark.parametrize(
    ("day", "quarters"),
    [(date(2026, 10, 25), 4 * 96 + 4), (date(2027, 3, 28), 4 * 96 - 4)],
)
async def test_the_request_counts_real_quarter_hours_when_the_clocks_change(
    provider: ElectricityPricesTibberProvider, tibber: FakeTibber, freezer: Any, day: date, quarters: int
) -> None:
    """A day of 25 or 23 hours asks for that many more or fewer prices, and all of them arrive."""
    now = datetime(day.year, day.month, day.day, 12, tzinfo=BERLIN)
    freezer.move_to(now)
    tibber.tomorrow_published = True

    prices = await _prices(provider, now)

    request = tibber.price_requests[-1]
    assert request["first"] == quarters
    assert base64.b64decode(request["after"]).decode() == midnight(now, BERLIN, -2).isoformat()
    assert len(prices) == quarters


async def test_a_contract_without_prices_yields_none(
    provider: ElectricityPricesTibberProvider, tibber: FakeTibber
) -> None:
    """Before a contract starts Tibber has no prices, which is an answer and not an error."""
    tibber.has_prices = False

    assert await _prices(provider) == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"error_code": "UNAUTHENTICATED"}, ElectricityPricesApiClientAuthenticationError),
        ({"status": HTTPStatus.UNAUTHORIZED}, ElectricityPricesApiClientAuthenticationError),
        ({"status": HTTPStatus.FORBIDDEN}, ElectricityPricesApiClientError),
        ({"status": HTTPStatus.BAD_GATEWAY}, ElectricityPricesApiClientError),
        ({"error_code": "GRAPHQL_VALIDATION_FAILED"}, ElectricityPricesApiClientError),
        ({"error_code": "RATE_LIMITED"}, ElectricityPricesApiClientRateLimitError),
        ({"status": HTTPStatus.TOO_MANY_REQUESTS}, ElectricityPricesApiClientRateLimitError),
        ({"exception": TimeoutError()}, ElectricityPricesApiClientCommunicationError),
    ],
)
async def test_failures_are_told_apart(
    provider: ElectricityPricesTibberProvider,
    tibber: FakeTibber,
    change: dict[str, Any],
    expected: type[Exception],
) -> None:
    """Only a rejected token counts as an authentication error; a 403 does not."""
    for name, value in change.items():
        setattr(tibber, name, value)

    with pytest.raises(ElectricityPricesApiClientError) as caught:
        await provider.async_get_account()

    assert type(caught.value) is expected


@pytest.mark.parametrize(
    ("header", "wait"), [("120", 120), ("soon", DEFAULT_RETRY_AFTER), ("inf", DEFAULT_RETRY_AFTER)]
)
async def test_rate_limit_carries_the_wait(
    provider: ElectricityPricesTibberProvider, tibber: FakeTibber, header: str, wait: float
) -> None:
    """The wait Tibber asks for reaches the coordinator."""
    tibber.status = HTTPStatus.TOO_MANY_REQUESTS
    tibber.headers = {"Retry-After": header}

    with pytest.raises(ElectricityPricesApiClientRateLimitError) as caught:
        await provider.async_get_account()

    assert caught.value.retry_after == wait


async def test_the_contract_decides_whether_a_home_has_prices(
    provider: ElectricityPricesTibberProvider, tibber: FakeTibber
) -> None:
    """Running and upcoming contracts count, ended and missing ones do not."""
    tibber.homes = [
        home("running", "Running", status="running", validFrom="2024-01-01T00:00:00Z"),
        home("upcoming", "Upcoming", status=None, validFrom=(NOW + timedelta(days=9)).isoformat()),
        home("ended", "Ended", status="ended", validTo=(NOW - timedelta(days=1)).isoformat()),
        home("none", ""),
    ]

    account = await provider.async_get_account()

    assert {channel.id: channel.has_prices for channel in account.channels} == {
        "running": True,
        "upcoming": True,
        "ended": False,
        "none": False,
    }
    assert account.channels[-1].name == "Example Street 1, München"
