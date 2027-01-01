"""Shared test fixtures."""

import asyncio
from collections.abc import AsyncIterator, Generator, Iterator, Mapping
import copy
from datetime import datetime, timedelta
from itertools import pairwise
import os
import sys
import time
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry, load_json_array_fixture
import text_unidecode

from custom_components.electricity_prices.api.epex_predictor import ElectricityPricesEpexPredictorSource
from custom_components.electricity_prices.api.tibber.client import ElectricityPricesTibberClient
from custom_components.electricity_prices.api.tibber.provider import parse_home
from custom_components.electricity_prices.api.tibber.queries import ElectricityPricesQueryType
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_HOME,
    CONF_OPTIONS,
    CONF_PROVIDER,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
    get_default_options,
)
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig, home_reference
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

# slugify looks for unidecode first and searches the whole path again for every name with an umlaut or an ß.
sys.modules.setdefault("unidecode", text_unidecode)

# Of processor time. The runners in CI need three to six times that of a Mac, depending on the day, so there is room for it.
SECONDS_PER_TEST = 40
_STARTED = pytest.StashKey[float]()

TEST_TOKEN = "test-access-token"
TEST_USER_ID = "user-1"
TEST_HOME_ID = "home-1"
TEST_HOME_TIME_ZONE = "Europe/Berlin"
TEST_HOME_SUBENTRY_ID = "01JTESTHOME1"
TEST_HOME_TITLE = "Teststraße 1, Berlin"

TEST_HOME: dict[str, Any] = {
    "id": TEST_HOME_ID,
    "type": "HOUSE",
    "appNickname": None,
    "timeZone": TEST_HOME_TIME_ZONE,
    "address": {
        "address1": "Teststraße 1",
        "postalCode": "10115",
        "city": "BERLIN",
        "country": "DE",
    },
    "meteringPointData": {"gridCompany": "Test Grid", "priceAreaCode": "DE", "estimatedAnnualConsumption": 3500},
    "currentSubscription": {
        "id": "subscription-1",
        "status": "running",
        "validFrom": "2024-01-01T00:00:00+01:00",
        "validTo": None,
        "priceInfo": {"current": {"currency": "EUR"}},
    },
    "features": {"realTimeConsumptionEnabled": False},
}

TEST_VIEWER: dict[str, Any] = {
    "userId": TEST_USER_ID,
    "name": "Test User",
    "login": "test@example.com",
    "accountType": ["tibber"],
    "homes": [TEST_HOME],
}


# Hour and price a day turns at: cheapest at night, cheap at noon, expensive in the morning, dearest from 18:00. Both kinds
# of period are found without relaxing the filters, which would multiply the time of every setup.
_DAY_SHAPE = (
    (0, 0.200),
    (5, 0.202),
    (7, 0.300),
    (9, 0.299),
    (12, 0.205),
    (15, 0.207),
    (18, 0.310),
    (21, 0.308),
    (24, 0.201),
)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    """Remember when a test began."""
    item.stash[_STARTED] = time.process_time()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]) -> Generator[None, Any, Any]:
    """Fail a test that takes too long, unless it is marked as slow with a reason."""
    report = yield
    used = time.process_time() - item.stash.get(_STARTED, time.process_time())
    if call.when == "call" and report.passed:
        slow = item.get_closest_marker("slow")
        if slow and not slow.args:
            report.outcome, report.longrepr = "failed", 'Say why it is slow: @pytest.mark.slow("reason")'
        elif not slow and used > SECONDS_PER_TEST:
            report.outcome = "failed"
            report.longrepr = (
                f"Took {used:.1f} s of processor time with its setup, more than {SECONDS_PER_TEST} s. "
                "See .agents/instructions/electricity.tests.instructions.md"
            )
    return report


def _day_price(quarter: int) -> tuple[float, str]:
    """Return price and level of a quarter hour of the day."""
    hour = quarter / 4
    (start, first), (end, last) = next(pair for pair in pairwise(_DAY_SHAPE) if hour < pair[1][0])
    total = round(first + (last - first) * (hour - start) / (end - start), 4)
    return total, "CHEAP" if total < 0.22 else "EXPENSIVE" if total > 0.29 else "NORMAL"


def _intervals(first_day: datetime, days: int) -> list[dict[str, Any]]:
    """Quarter-hourly prices for whole days, starting at the midnight given."""
    intervals = []
    for index in range(days * 96):
        starts_at = first_day + timedelta(minutes=15 * index)
        total, level = _day_price(index % 96)
        intervals.append(
            {
                "startsAt": starts_at.isoformat(),
                "total": total,
                "energy": round(total * 0.6, 4),
                "tax": round(total * 0.4, 4),
                "level": level,
            }
        )
    return intervals


def _price_response(query_type: ElectricityPricesQueryType) -> dict[str, Any]:
    """Answer a price query with four days of prices around today in the home's time zone."""
    today = dt_util.now(ZoneInfo(TEST_HOME_TIME_ZONE)).replace(hour=0, minute=0, second=0, microsecond=0)
    history = _intervals(today - timedelta(days=2), 2)
    if query_type is ElectricityPricesQueryType.PRICE_INFO_RANGE:
        subscription: dict[str, Any] = {
            "priceInfoRange": {
                "pageInfo": {"count": len(history), "hasNextPage": False, "endCursor": None},
                "edges": [{"node": node} for node in history],
            }
        }
    else:
        subscription = {
            "priceInfoRange": {"pageInfo": {"count": len(history)}, "edges": [{"node": node} for node in history]},
            "priceInfo": {"today": _intervals(today, 1), "tomorrow": _intervals(today + timedelta(days=1), 1)},
        }
    return {"viewer": {"home": {"id": TEST_HOME_ID, "currentSubscription": subscription}}}


@pytest.fixture(autouse=True)
async def enable_event_loop_debug() -> None:
    """Replace the plugin's fixture, which always turns the slow debug mode on; the weekly run sets the variable."""
    asyncio.get_running_loop().set_debug(bool(os.environ.get("PYTHONASYNCIODEBUG")))


@pytest.fixture(autouse=True)
def forecast_pauses() -> Iterator[None]:
    """Forget the pause a forecast server asked for, which the class keeps beyond a test."""
    with patch.dict(ElectricityPricesEpexPredictorSource._paused_until, clear=True):  # noqa: SLF001
        yield


@pytest.fixture
def berlin() -> Iterator[ZoneInfo]:
    """Run a test in Europe/Berlin (DST), then restore the default time zone."""
    previous = dt_util.get_default_time_zone()
    zone = ZoneInfo("Europe/Berlin")
    dt_util.set_default_time_zone(zone)
    yield zone
    dt_util.set_default_time_zone(previous)


@pytest.fixture
def prices_2026_12_06() -> list[dict]:
    """The quarter-hour prices of 2026-12-06 in Germany: a flat day with one evening peak around 17:00-20:30."""
    start = datetime(2026, 12, 6, tzinfo=ZoneInfo("Europe/Berlin"))
    return [
        {"startsAt": start + timedelta(minutes=15 * i), "total": price / 100, "level": "NORMAL"}
        for i, price in enumerate(load_json_array_fixture("prices_2026_12_06.json"))
    ]


def make_home_config(
    *,
    provider: str = "tibber",
    home_id: str = TEST_HOME_ID,
    title: str = TEST_HOME_TITLE,
    home: Mapping[str, Any] | None = None,
    options: Mapping[str, Any] | None = None,
) -> ElectricityPricesHomeConfig:
    """Return a home of a config entry that Home Assistant does not know, for tests without hass."""
    subentry = home_subentry(home_id=home_id, title=title, home=home, options=options)
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"{provider}_{TEST_USER_ID}",
        data={CONF_PROVIDER: provider},
        subentries_data=[subentry],
    )
    return ElectricityPricesHomeConfig(entry, entry.subentries[subentry["subentry_id"]])


def home_subentry(
    *,
    subentry_id: str = TEST_HOME_SUBENTRY_ID,
    home_id: str = TEST_HOME_ID,
    key: str | None = None,
    title: str = TEST_HOME_TITLE,
    home: Mapping[str, Any] | None = None,
    options: Mapping[str, Any] | None = None,
) -> ConfigSubentryDataWithId:
    """Return a home's subentry, shaped as the config flow creates it."""
    return ConfigSubentryDataWithId(
        subentry_id=subentry_id,
        subentry_type=SUBENTRY_TYPE_HOME,
        unique_id=key or home_id,
        title=title,
        data={
            **home_reference(home_id, key or home_id),
            CONF_HOME: parse_home({**TEST_HOME, "id": home_id}).as_dict(include_raw=False) | dict(home or {}),
            CONF_OPTIONS: dict(get_default_options("EUR") if options is None else options),
        },
    )


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """A config entry for an account with one home, shaped as the config flow creates it; not yet added to hass."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"Tibber ({TEST_VIEWER['login']})",
        unique_id=f"tibber_{TEST_USER_ID}",
        data={
            CONF_PROVIDER: "tibber",
            CONF_ACCESS_TOKEN: TEST_TOKEN,
            CONF_ACCOUNT_ID: TEST_USER_ID,
            CONF_ACCOUNT_NAME: TEST_VIEWER["login"],
        },
        subentries_data=[home_subentry()],
    )


@pytest.fixture
def home_config(config_entry: MockConfigEntry) -> ElectricityPricesHomeConfig:
    """The home of ``config_entry``."""
    return ElectricityPricesHomeConfig(config_entry, config_entry.subentries[TEST_HOME_SUBENTRY_ID])


@pytest.fixture
def tibber_viewer() -> dict[str, Any]:
    """The account ``mock_api`` answers the account query with; change it before the query to vary the answer."""
    return copy.deepcopy(TEST_VIEWER)


@pytest.fixture
def mock_api(tibber_viewer: dict[str, Any]) -> Iterator[AsyncMock]:
    """
    Replace the Tibber client's lowest request method, so every import site and the payload handling stay real.

    The default answers the account query with ``tibber_viewer`` and every price query with four days of prices;
    set ``side_effect`` to an exception to fail every query.
    """

    async def answer(
        _client: ElectricityPricesTibberClient,
        data: dict | None = None,
        headers: dict | None = None,
        query_type: ElectricityPricesQueryType = ElectricityPricesQueryType.USER,
    ) -> dict[str, Any]:
        if query_type is ElectricityPricesQueryType.USER:
            return {"viewer": tibber_viewer}
        return _price_response(query_type)

    with patch.object(ElectricityPricesTibberClient, "_api_wrapper", autospec=True, side_effect=answer) as api_wrapper:
        yield api_wrapper


@pytest.fixture
def mock_setup_entry() -> Iterator[AsyncMock]:
    """Skip setting up the entry a config flow creates, for flow tests that should not depend on setup."""
    with patch("custom_components.electricity_prices.async_setup_entry", return_value=True) as setup_entry:
        yield setup_entry


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    mock_api: AsyncMock,
) -> AsyncIterator[MockConfigEntry]:
    """Set up ``config_entry`` with ``mock_api`` active, return it loaded, and unload it afterwards."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    yield config_entry
    if config_entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(config_entry.entry_id)
        await hass.async_block_till_done()
