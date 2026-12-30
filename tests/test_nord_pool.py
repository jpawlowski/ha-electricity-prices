"""Nord Pool, against invented answers in the form of its data portal."""

from datetime import UTC, datetime, timedelta
import json
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.electricity_prices.api import (
    EXCHANGE_SERVICES,
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesInterval,
    ElectricityPricesNordPoolService,
)
from custom_components.electricity_prices.api.nord_pool.client import AREAS
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .fees_question import answer_fees

API = "https://dataportal-api.nordpoolgroup.com/api/DayAheadPrices"
CET = ZoneInfo("Europe/Oslo")
TODAY = datetime(2026, 12, 29, tzinfo=CET)
TOMORROW = TODAY + timedelta(days=1)
QUARTER = timedelta(minutes=15)


def answer(
    day: datetime,
    area: str = "SE3",
    currency: str = "SEK",
    *,
    price: float | None = 100.0,
    state: str = "Final",
) -> dict[str, Any]:
    """Return one delivery day in quarter hours, all at the same price."""
    start = day.astimezone(UTC)
    end = (day + timedelta(days=1)).astimezone(UTC)
    moments = [start + QUARTER * index for index in range((end - start) // QUARTER)]
    return {
        "deliveryAreas": [area],
        "currency": currency,
        "multiAreaEntries": [
            {
                "deliveryStart": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "deliveryEnd": (moment + QUARTER).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "entryPerArea": {area: price},
            }
            for moment in moments
        ],
        "areaStates": [{"state": state, "areas": [area]}],
    }


def serve(aioclient_mock: AiohttpClientMocker, area: str = "SE3", currency: str = "SEK", **kwargs: Any) -> None:
    """Answer every request with the day it asks for."""

    async def respond(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        day = datetime.fromisoformat(url.query["date"]).replace(tzinfo=CET)
        return AiohttpClientMockResponse(method, url, json=answer(day, area, currency, **kwargs))

    aioclient_mock.get(API, side_effect=respond)


class Clock:
    """A time of day that a test moves."""

    def __init__(self) -> None:
        """Start in the afternoon of today."""
        self.now = TODAY + timedelta(hours=14)

    def __call__(self) -> datetime:
        """Return the time."""
        return self.now


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refusal counts for the whole process, so it must not reach the next test."""
    monkeypatch.setattr(ElectricityPricesNordPoolService, "_paused_until", None)


@pytest.fixture
def clock() -> Clock:
    """The clock of the source."""
    return Clock()


@pytest.fixture
async def provider(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, clock: Clock
) -> ElectricityPricesNordPoolService:
    """The source, on a session that reaches nobody."""
    return ElectricityPricesNordPoolService({}, session=async_get_clientsession(hass), user_agent="Test/1.0", now=clock)


async def _prices(
    provider: ElectricityPricesNordPoolService, zone: str = "SE3", start: datetime = TODAY, end: datetime = TOMORROW
) -> list[ElectricityPricesInterval]:
    return await provider.async_get_prices(ZONES[zone], start, end)


@pytest.mark.unit
def test_the_service_is_offered_last() -> None:
    """With every zone in a currency of its own."""
    assert list(EXCHANGE_SERVICES)[-1] == "nord_pool"
    assert AREAS.keys() <= ZONES.keys()
    assert len(set(AREAS.values())) == len(AREAS)
    assert {ZONES[code].currency for code in AREAS} == {"DKK", "EUR", "NOK", "PLN", "RON", "SEK"}


@pytest.mark.unit
async def test_the_request_and_the_conversion(
    provider: ElectricityPricesNordPoolService, aioclient_mock: AiohttpClientMocker
) -> None:
    """Prices per MWh become prices per kWh, in the currency asked for and without any exchange rate."""
    serve(aioclient_mock, price=250.0)

    prices = await _prices(provider)

    assert len(prices) == 96
    assert prices[0].start == TODAY
    assert prices[-1].end == TOMORROW
    assert (prices[0].total, prices[0].energy, prices[0].tax, prices[0].level) == (0.25, 0.25, 0.0, None)
    [(_, url, _, headers)] = aioclient_mock.mock_calls
    assert dict(url.query) == {"date": "2026-12-29", "market": "DayAhead", "deliveryArea": "SE3", "currency": "SEK"}
    assert headers["User-Agent"] == "Test/1.0"


@pytest.mark.unit
@pytest.mark.parametrize(("zone", "area", "currency"), [("DE-LU", "GER", "EUR"), ("RO", "TEL", "RON")])
async def test_areas_with_other_names(
    provider: ElectricityPricesNordPoolService,
    aioclient_mock: AiohttpClientMocker,
    zone: str,
    area: str,
    currency: str,
) -> None:
    """Nord Pool calls two zones differently."""
    serve(aioclient_mock, area, currency)

    assert len(await _prices(provider, zone, TODAY, TODAY + QUARTER)) == 1
    assert aioclient_mock.mock_calls[0][1].query["deliveryArea"] == area


@pytest.mark.unit
async def test_a_day_east_of_central_europe_touches_two_delivery_days(
    provider: ElectricityPricesNordPoolService, aioclient_mock: AiohttpClientMocker
) -> None:
    """Its first hour belongs to the delivery day before."""
    serve(aioclient_mock, "EE", "EUR")
    start = TODAY.replace(tzinfo=ZoneInfo("Europe/Tallinn"))

    prices = await _prices(provider, "EE", start, start + timedelta(days=1))

    assert [call[1].query["date"] for call in aioclient_mock.mock_calls] == ["2026-12-28", "2026-12-29"]
    assert len(prices) == 96
    assert prices[0].start == start
    assert prices[-1].end == start + timedelta(days=1)


@pytest.mark.unit
@pytest.mark.parametrize(("day", "quarters"), [(datetime(2026, 3, 29), 92), (datetime(2026, 10, 25), 100)])
async def test_days_when_the_clock_changes(
    provider: ElectricityPricesNordPoolService,
    aioclient_mock: AiohttpClientMocker,
    day: datetime,
    quarters: int,
) -> None:
    """They have 23 and 25 hours."""
    serve(aioclient_mock)
    start, end = day.replace(tzinfo=CET), (day + timedelta(days=1)).replace(tzinfo=CET)

    prices = await _prices(provider, start=start, end=end)

    assert aioclient_mock.call_count == 1
    assert len({price.start for price in prices}) == quarters


@pytest.mark.unit
@pytest.mark.parametrize(
    "reply",
    [
        pytest.param({"status": 204}, id="no-content"),
        pytest.param({"text": ""}, id="empty-body"),
        pytest.param({"json": answer(TODAY, state="Preliminary")}, id="preliminary"),
        pytest.param({"json": {**answer(TODAY), "multiAreaEntries": []}}, id="no-entries"),
    ],
)
async def test_no_prices_yet(
    provider: ElectricityPricesNordPoolService, aioclient_mock: AiohttpClientMocker, reply: dict[str, Any]
) -> None:
    """Nothing is no error, and prices that can still change are not taken."""
    aioclient_mock.get(API, **reply)

    assert await _prices(provider) == []


@pytest.mark.unit
async def test_a_missing_price_stays_a_gap(
    provider: ElectricityPricesNordPoolService, aioclient_mock: AiohttpClientMocker
) -> None:
    """It is never taken for zero."""
    aioclient_mock.get(API, json=answer(TODAY, price=None))

    assert await _prices(provider) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("reply", "message"),
    [
        pytest.param({"json": answer(TODAY, currency="EUR")}, "EUR instead of SEK", id="currency"),
        pytest.param({"json": answer(TODAY, "SE4")}, "unknown form", id="other-area"),
        pytest.param({"json": {**answer(TODAY), "areaStates": []}}, "unknown form", id="no-state"),
        # The mocker would turn NaN into null, so it is written out here
        pytest.param({"text": json.dumps(answer(TODAY, price=float("nan")))}, "unknown form", id="not-a-number"),
        pytest.param({"json": answer(TODAY, price=True)}, "unknown form", id="a-truth-value"),
        pytest.param({"json": []}, "unknown form", id="list"),
        pytest.param({"text": "<html>"}, "unknown form", id="no-json"),
        pytest.param({"status": 503}, "503", id="maintenance"),
    ],
)
async def test_failures(
    provider: ElectricityPricesNordPoolService,
    aioclient_mock: AiohttpClientMocker,
    reply: dict[str, Any],
    message: str,
) -> None:
    """All of them are tried again, without a pause."""
    aioclient_mock.get(API, **reply)

    for _ in range(2):
        with pytest.raises(ElectricityPricesApiClientTransientError, match=message):
            await _prices(provider)

    assert aioclient_mock.call_count == 2


@pytest.mark.unit
@pytest.mark.parametrize(
    ("reply", "pause"),
    [
        pytest.param({"status": 401}, timedelta(hours=1), id="unauthorized"),
        pytest.param({"status": 403}, timedelta(hours=1), id="forbidden"),
        pytest.param({"status": 429}, timedelta(hours=1), id="too-many"),
        pytest.param({"status": 429, "headers": {"Retry-After": "7200"}}, timedelta(hours=2), id="retry-after"),
    ],
)
async def test_a_refusal_pauses_the_source(
    hass: HomeAssistant,
    provider: ElectricityPricesNordPoolService,
    aioclient_mock: AiohttpClientMocker,
    clock: Clock,
    reply: dict[str, Any],
    pause: timedelta,
) -> None:
    """No request goes out meanwhile, and there is no login to renew."""
    aioclient_mock.get(API, **reply)

    with pytest.raises(ElectricityPricesApiClientError) as caught:
        await _prices(provider)
    assert not isinstance(caught.value, ElectricityPricesApiClientAuthenticationError)

    another = ElectricityPricesNordPoolService(
        {}, session=async_get_clientsession(hass), user_agent="Test/1.0", now=clock
    )
    with pytest.raises(ElectricityPricesApiClientTransientError, match="leaving it alone"):
        await _prices(another, "SE4")
    assert aioclient_mock.call_count == 1, "a new attempt to set up waits too"

    clock.now += pause - timedelta(seconds=1)
    with pytest.raises(ElectricityPricesApiClientTransientError, match="leaving it alone"):
        await _prices(provider, "SE4")
    assert aioclient_mock.call_count == 1

    clock.now += timedelta(seconds=1)
    aioclient_mock.clear_requests()
    serve(aioclient_mock)
    assert len(await _prices(provider)) == 96


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T13:00:00+00:00")
async def test_setup_asks_for_a_confirmation(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Without the tick there is no entry, and the tick is not stored."""
    serve(aioclient_mock)
    hass.config.country = "SE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"homes": ["SE3"]})
    result = await flow.async_configure(result["flow_id"], {"service_1": "nord_pool"})
    assert result["step_id"] == "service_nord_pool"
    [key] = result["data_schema"].schema
    assert key == "confirm"

    result = await flow.async_configure(result["flow_id"], {"confirm": False})
    assert result["step_id"] == "service_nord_pool"
    assert result["errors"] == {"base": "not_confirmed"}
    assert aioclient_mock.call_count == 0

    result = await answer_fees(flow, await flow.async_configure(result["flow_id"], {"confirm": True}))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert dict(entry.data) == {
        "provider": "exchange",
        "services": ["nord_pool"],
        "account_id": "public",
        "account_name": "",
    }
    state = hass.states.get("sensor.sweden_south_central_stockholm_current_electricity_price")
    assert state is not None
    assert float(state.state) == 0.1

    # Another zone is added without asking again
    result = await hass.config_entries.subentries.async_init((entry.entry_id, "home"), context={"source": SOURCE_USER})
    assert "confirm" not in result["data_schema"].schema
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.unit
async def test_a_refusal_stops_the_days_that_are_left(
    provider: ElectricityPricesNordPoolService,
    aioclient_mock: AiohttpClientMocker,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another zone can be refused while this one is fetching day after day."""

    async def refused_meanwhile(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        monkeypatch.setattr(ElectricityPricesNordPoolService, "_paused_until", clock.now + timedelta(hours=1))
        return AiohttpClientMockResponse(method, url, json=answer(TODAY))

    aioclient_mock.get(API, side_effect=refused_meanwhile)

    with pytest.raises(ElectricityPricesApiClientTransientError, match="leaving it alone"):
        await _prices(provider, end=TOMORROW + timedelta(days=2))
    assert aioclient_mock.call_count == 1


@pytest.mark.unit
async def test_a_range_over_the_repeated_hour_is_not_empty(
    provider: ElectricityPricesNordPoolService, aioclient_mock: AiohttpClientMocker
) -> None:
    """02:30 in summer time is before 02:15 in winter time, though the clock says otherwise."""
    serve(aioclient_mock)
    start = datetime(2026, 10, 25, 2, 30, tzinfo=CET)

    assert len(await _prices(provider, start=start, end=start.replace(minute=15, fold=1))) == 3
