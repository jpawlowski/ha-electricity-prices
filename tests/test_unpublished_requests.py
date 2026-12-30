"""Nothing is asked of a price source that nobody can have published yet, whoever wants it."""

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
    ElectricityPricesHome,
    ElectricityPricesOctopusGermanyProvider,
    ElectricityPricesPriceSource,
)
from custom_components.electricity_prices.api.tibber.provider import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.shared_prices import publishable_end
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from tests.test_entsoe import API as ENTSOE, TOKEN, document, series
from tests.test_octopus_germany import CREDENTIALS, OctopusServer, agreement, dynamic, fixed, malo, place

from .fees_question import answer_fees

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
TOMORROW = TODAY + timedelta(days=1)
END_OF_TOMORROW = TODAY + timedelta(days=2)
NEXT_WEEK = TODAY + timedelta(days=6)
QUARTER = timedelta(minutes=15)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("zone", "now", "end"),
    [
        pytest.param("Europe/Berlin", "2026-12-29T11:59", TOMORROW, id="before-the-auction"),
        pytest.param("Europe/Berlin", "2026-12-29T12:00", END_OF_TOMORROW, id="after-the-auction"),
        # Helsinki's new day has begun, Brussels' has not: today's prices were auctioned yesterday
        pytest.param("Europe/Helsinki", "2026-12-28T23:30", TOMORROW, id="east-of-the-market"),
        # West of the market, the last hour of a day belongs to the next auction
        pytest.param("Europe/Lisbon", "2026-12-29T11:00", TODAY + timedelta(hours=24), id="west-of-the-market"),
    ],
)
def test_how_far_there_can_be_prices(zone: str, now: str, end: datetime) -> None:
    """`now` is the time in Brussels; `end` names the local midnight, which is 23:00 for Lisbon."""
    moment = datetime.fromisoformat(now).replace(tzinfo=ZoneInfo("Europe/Brussels"))
    expected = end.replace(tzinfo=ZoneInfo(zone))
    if zone == "Europe/Lisbon":
        expected = expected - timedelta(hours=1)

    assert publishable_end(ZoneInfo(zone), moment).timestamp() == expected.timestamp()


class _Tibber:
    """Tibber's two queries, with prices up to the end of a day."""

    def __init__(self, known_until: datetime) -> None:
        self.provider = ElectricityPricesTibberProvider(
            {"access_token": "token"}, session=Mock(), user_agent="test", now=lambda: datetime.now(UTC)
        )
        nodes = []
        moment = (TODAY - timedelta(days=2)).astimezone(UTC)
        while moment < known_until:
            nodes.append({"startsAt": moment.isoformat(), "total": 0.3, "energy": 0.2, "tax": 0.1, "level": "CHEAP"})
            moment += QUARTER
        self.recent = AsyncMock(return_value=nodes)
        self.provider._client.async_get_price_info = self.recent  # noqa: SLF001


def _pool(provider: ElectricityPricesPriceSource, home: ElectricityPricesHome) -> ElectricityPricesIntervalPool:
    pool = ElectricityPricesIntervalPool(home_id=home.id, provider=provider)
    pool.set_home_source(lambda: home)
    return pool


async def _ask(pool: ElectricityPricesIntervalPool, end: datetime = NEXT_WEEK) -> list[dict[str, Any]]:
    intervals, _ = await pool.get_intervals(TODAY, end, track_degraded=False)
    return intervals


HOME = ElectricityPricesHome(id="home-1", timezone="Europe/Berlin", currency="EUR")


@pytest.mark.unit
async def test_tibber_is_not_asked_again_for_days_nobody_has(freezer: FrozenDateTimeFactory) -> None:
    """Before the auction, a search over a week costs the one request for today."""
    freezer.move_to(TODAY + timedelta(hours=9))
    tibber = _Tibber(TOMORROW)
    pool = _pool(tibber.provider, HOME)

    for _ in range(3):
        assert len(await _ask(pool)) == 96

    assert tibber.recent.await_count == 1


@pytest.mark.unit
async def test_a_tomorrow_that_is_late_is_not_asked_for_at_every_call(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(TODAY + timedelta(hours=14))
    tibber = _Tibber(TOMORROW)
    pool = _pool(tibber.provider, HOME)

    for _ in range(3):
        await _ask(pool)
    assert tibber.recent.await_count == 1

    freezer.tick(timedelta(minutes=6))
    await _ask(pool)
    assert tibber.recent.await_count == 2

    # The sensors keep their own times
    await pool.get_sensor_data()
    assert tibber.recent.await_count == 3


@pytest.mark.unit
async def test_tomorrow_is_asked_for_once_the_auction_has_closed(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(TODAY + timedelta(hours=9))
    tibber = _Tibber(END_OF_TOMORROW)
    pool = _pool(tibber.provider, HOME)
    assert len(await _ask(pool)) == 96 * 2, "the recent days come with whatever Tibber has"

    freezer.move_to(TODAY + timedelta(hours=14))
    await _ask(pool)

    assert tibber.recent.await_count == 1


async def _octopus(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, contract: dict[str, Any]
) -> tuple[OctopusServer, ElectricityPricesIntervalPool]:
    server = OctopusServer(aioclient_mock)
    server.now = TODAY + timedelta(hours=9)
    server.accounts = {"A-1": [place(malo(contract))]}
    provider = ElectricityPricesOctopusGermanyProvider(
        CREDENTIALS, session=async_get_clientsession(hass), user_agent="Test/1.0", now=lambda: server.now
    )
    [home] = (await provider.async_get_account()).homes
    server.calls.clear()
    return server, _pool(provider, home)


@pytest.mark.unit
async def test_octopus_is_not_asked_past_today_before_the_auction_for_a_dynamic_tariff(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(TODAY + timedelta(hours=9))
    server, pool = await _octopus(hass, aioclient_mock, dynamic([30.0] * 96))
    assert len(await _ask(pool)) == 96
    asked = len(server.calls)

    server.now += timedelta(hours=1)
    freezer.tick(timedelta(hours=1))
    await _ask(pool)

    assert len(server.calls) == asked


@pytest.mark.unit
async def test_octopus_answers_any_day_of_a_tariff_that_is_set_ahead(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """A fixed price is known for every day, which a search may use."""
    freezer.move_to(TODAY + timedelta(hours=9))
    _, pool = await _octopus(hass, aioclient_mock, agreement(fixed(25, 29.75)))

    assert len(await _ask(pool)) == 96 * 6


@pytest.mark.integration
@pytest.mark.parametrize(
    ("hour", "requests"),
    [
        pytest.param(9, 0, id="before-the-auction"),
        # Once more for the late tomorrow, after the five minutes its absence counts
        pytest.param(14, 1, id="after"),
    ],
)
async def test_an_action_over_five_days_does_not_ask_entso_e_again_and_again(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    hour: int,
    requests: int,
) -> None:
    freezer.move_to(TODAY + timedelta(hours=hour))
    # Today is there; tomorrow is late
    week = document(series({1: 100.0}, start=TODAY - timedelta(days=6), end=TOMORROW))
    aioclient_mock.get(ENTSOE, text=week)
    hass.config.country = "DE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"homes": ["DE-LU"]})
    result = await flow.async_configure(result["flow_id"], {"service_1": "entsoe"})
    result = await answer_fees(flow, await flow.async_configure(result["flow_id"], {"security_token": TOKEN}))
    await hass.async_block_till_done()

    async def search() -> None:
        await hass.services.async_call(
            DOMAIN,
            "find_cheapest_block",
            {"duration": {"hours": 2}, "search_end": TODAY + timedelta(days=5)},
            blocking=True,
            return_response=True,
        )
        await hass.async_block_till_done()

    await search()
    aioclient_mock.mock_calls.clear()
    for _ in range(3):
        # Past what a source keeps of an answer it got, and not so far that the sensors ask
        freezer.tick(timedelta(minutes=3))
        await search()

    assert len(aioclient_mock.mock_calls) == requests, [str(call[1]) for call in aioclient_mock.mock_calls]
    await hass.config_entries.async_unload(result["result"].entry_id)
