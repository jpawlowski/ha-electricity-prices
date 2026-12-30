"""ENTSO-E, against invented answers in the form of its web API."""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
import logging
from traceback import format_exception
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from yarl import URL

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    ElectricityPricesEntsoeService,
    ElectricityPricesInterval,
)
from custom_components.electricity_prices.api.entsoe.client import AREAS, parse_prices
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import CURRENCY_INFO, CURRENCY_NAMES, DOMAIN
from custom_components.electricity_prices.coordinator.helpers import get_tomorrow_coverage
from custom_components.electricity_prices.coordinator.time_service import (
    ElectricityPricesTimeService,
    get_market_day_end,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .fees_question import answer_fees
from .test_smard import ECB

API = "https://web-api.tp.entsoe.eu/api"
TOKEN = "invented-token"
BERLIN = ZoneInfo("Europe/Berlin")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
TOMORROW = TODAY + timedelta(days=1)
QUARTER = timedelta(minutes=15)

NO_DATA = """<?xml version="1.0" encoding="UTF-8"?>
<Acknowledgement_MarketDocument xmlns="urn:iec62325.351:tc57wg16:451-1:acknowledgementdocument:7:0">
  <Reason><code>999</code><text>No matching data found for Data item</text></Reason>
</Acknowledgement_MarketDocument>"""
REFUSED = NO_DATA.replace("999", "A01").replace("No matching data found for Data item", "Delivered time interval")


def series(
    points: dict[int, float],
    *,
    start: datetime = TODAY,
    end: datetime = TOMORROW,
    resolution: str = "PT15M",
    auction: int | None = 1,
    currency: str = "EUR",
    curve: str = "A03",
    unit: str = "MWH",
    contract: str = "A01",
) -> str:
    """Return one auction."""
    number = "classificationSequence_AttributeInstanceComponent.position"
    listed = "".join(
        f"<Point><position>{position}</position><price.amount>{price}</price.amount></Point>"
        for position, price in points.items()
    )
    return f"""<TimeSeries>
      {f"<{number}>{auction}</{number}>" if auction else ""}
      <contract_MarketAgreement.type>{contract}</contract_MarketAgreement.type>
      <currency_Unit.name>{currency}</currency_Unit.name><price_Measure_Unit.name>{unit}</price_Measure_Unit.name>
      <curveType>{curve}</curveType>
      <Period>
        <timeInterval><start>{_utc(start)}</start><end>{_utc(end)}</end></timeInterval>
        <resolution>{resolution}</resolution>{listed}
      </Period></TimeSeries>"""


def document(*auctions: str) -> str:
    """Return a whole answer."""
    namespace = "urn:iec62325.351:tc57wg16:451-3:publicationdocument:7:3"
    return f'<Publication_MarketDocument xmlns="{namespace}">{"".join(auctions)}</Publication_MarketDocument>'


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%MZ")


@pytest.fixture
async def provider(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> ElectricityPricesEntsoeService:
    """The source with an invented token, on a session that reaches nobody."""
    return ElectricityPricesEntsoeService(
        {"security_token": f" {TOKEN}\n"},
        session=async_get_clientsession(hass),
        user_agent="Test/1.0",
        now=lambda: TODAY + timedelta(hours=14),
    )


async def _prices(
    provider: ElectricityPricesEntsoeService, zone: str = "DE-LU", start: datetime = TODAY, end: datetime = TOMORROW
) -> list[ElectricityPricesInterval]:
    return await provider.async_get_prices(ZONES[zone], start, end)


@pytest.mark.unit
def test_every_zone_has_a_name_and_a_code_of_its_own() -> None:
    """A code used twice would show the prices of a neighbour."""
    assert AREAS.keys() <= ZONES.keys()
    assert len(set(AREAS.values())) == len(AREAS)
    assert {len(area) for area in AREAS.values()} == {16}


@pytest.mark.unit
async def test_left_out_points_repeat_the_one_before(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker
) -> None:
    """Up to the end of the day, and the request covers whole days of the zone."""
    aioclient_mock.get(API, text=document(series({1: 100.0, 3: -20.0, 5: 40.0})))

    prices = await _prices(provider)

    assert [price.total for price in prices[:5]] == [0.1, 0.1, -0.02, -0.02, 0.04]
    assert len(prices) == 96
    assert prices[-1].end == TOMORROW
    assert prices[-1].total == 0.04
    [(_, url, _, headers)] = aioclient_mock.mock_calls
    assert dict(url.query) == {
        "documentType": "A44",
        "contract_MarketAgreement.type": "A01",
        "in_Domain": "10Y1001A1001A82H",
        "out_Domain": "10Y1001A1001A82H",
        "periodStart": "202612282300",
        "periodEnd": "202612292300",
        "securityToken": TOKEN,
    }
    assert headers["User-Agent"] == "Test/1.0"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("auctions", "expected"),
    [
        pytest.param([series({1: 9.0}, auction=2), series({1: 1.0})], {15: 1.0}, id="the-coupled-auction-counts"),
        pytest.param(
            [series({1: 9.0}, auction=2), series({1: 1.0}, resolution="PT60M")], {60: 1.0}, id="also-when-it-is-coarser"
        ),
        pytest.param([series({1: 9.0}, contract="A07"), series({1: 1.0})], {15: 1.0}, id="not-the-intraday-one"),
        pytest.param(
            [series({1: 9.0}, resolution="PT60M"), series({1: 1.0})], {15: 1.0}, id="the-finer-of-the-same-auction"
        ),
        pytest.param([series({1: 1.0}, auction=None)], {15: 1.0}, id="no-number"),
        pytest.param([series({1: 1.0}, resolution="PT30M")], {30: 1.0}, id="half-hours"),
    ],
)
def test_one_price_for_each_moment(auctions: list[str], expected: dict[int, float]) -> None:
    """Several auctions and resolutions of a day never mix."""
    [(currency, prices)] = parse_prices(document(*auctions)).items()

    assert currency == "EUR"
    assert {(end - start) // timedelta(minutes=1): price for start, end, price in prices} == expected
    assert sum((end - start for start, end, _ in prices), timedelta()) == timedelta(days=1)


@pytest.mark.unit
def test_another_auction_never_stands_in() -> None:
    """It can be published first, and its prices would stay for the whole day."""
    local = series({1: 9.0}, auction=2, start=TODAY, end=TOMORROW + timedelta(days=1))
    prices = parse_prices(document(series({1: 1.0, 3: 3.0}, curve="A01"), local))["EUR"]

    assert [(start, price) for start, _, price in prices] == [(TODAY, 1.0), (TODAY + 2 * QUARTER, 3.0)]


@pytest.mark.unit
def test_a_gap_stays_a_gap_where_points_do_not_repeat() -> None:
    """Only one kind of curve leaves out repeated points."""
    prices = parse_prices(document(series({1: 1.0, 3: 3.0}, curve="A01")))["EUR"]

    assert [(start, price) for start, _, price in prices] == [(TODAY, 1.0), (TODAY + 2 * QUARTER, 3.0)]


@pytest.mark.unit
@pytest.mark.parametrize(("day", "quarters"), [(datetime(2026, 3, 29), 92), (datetime(2026, 10, 25), 100)])
async def test_days_when_the_clock_changes(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker, day: datetime, quarters: int
) -> None:
    """They have 23 and 25 hours."""
    start, end = day.replace(tzinfo=BERLIN), (day + timedelta(days=1)).replace(tzinfo=BERLIN)
    aioclient_mock.get(API, text=document(series({1: 1.0}, start=start, end=end)))

    prices = await _prices(provider, start=start, end=end)

    assert len({price.start for price in prices}) == quarters


@pytest.mark.unit
async def test_a_long_range_is_asked_for_in_parts(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker
) -> None:
    """An answer holds a limited number of days; none is lost or there twice."""
    start = TODAY - timedelta(days=99)
    aioclient_mock.get(API, text=document(series({1: 1.0}, start=start, resolution="PT60M")))

    prices = await _prices(provider, start=start)

    assert aioclient_mock.call_count == 3
    assert prices[0].start == start
    assert prices[-1].end == TOMORROW
    assert all(before.end == after.start for before, after in pairwise(prices))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("currency", "expected"), [pytest.param("EUR", 0.42, id="euro"), pytest.param("PLN", 0.1, id="own-currency")]
)
async def test_only_euro_is_converted(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker, currency: str, expected: float
) -> None:
    """Some zones publish in the currency households pay in."""
    aioclient_mock.get(API, text=document(series({1: 100.0}, currency=currency)))
    aioclient_mock.get(f"{ECB}/D.PLN.EUR.SP00.A", text="TIME_PERIOD,OBS_VALUE\n2026-12-23,4.2\n")

    assert (await _prices(provider, "PL"))[0].total == pytest.approx(expected)


@pytest.mark.unit
async def test_a_foreign_currency_is_an_error(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker
) -> None:
    """Taking pounds for euros would show a wrong price."""
    aioclient_mock.get(API, text=document(series({1: 100.0}, currency="GBP")))

    with pytest.raises(ElectricityPricesApiClientTransientError, match="GBP"):
        await _prices(provider)


@pytest.mark.unit
async def test_no_prices_yet(provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker) -> None:
    """Before the auction there is nothing, which is no error."""
    aioclient_mock.get(API, text=NO_DATA)

    assert await _prices(provider) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("answer", "error", "message"),
    [
        pytest.param({"status": 401}, ElectricityPricesApiClientAuthenticationError, "token", id="token"),
        pytest.param({"status": 429}, ElectricityPricesApiClientRateLimitError, "wait", id="too-many"),
        pytest.param({"status": 503}, ElectricityPricesApiClientTransientError, "503", id="maintenance"),
        pytest.param(
            {"status": 400, "text": REFUSED},
            ElectricityPricesApiClientTransientError,
            "Delivered time interval",
            id="refused",
        ),
        pytest.param({"text": "<html>"}, ElectricityPricesApiClientTransientError, "unknown form", id="no-xml"),
        pytest.param({"text": "<html/>"}, ElectricityPricesApiClientTransientError, "unknown form", id="other-xml"),
        pytest.param(
            {"text": "<!DOCTYPE a [<!ENTITY b 'c'>]>" + NO_DATA},
            ElectricityPricesApiClientTransientError,
            "unknown form",
            id="entities",
        ),
        pytest.param(
            {"text": document(series({1: 1.0}, unit="KWH"))},
            ElectricityPricesApiClientTransientError,
            "KWH",
            id="unit",
        ),
        pytest.param(
            {"text": document(series({1: float("nan")}))},
            ElectricityPricesApiClientTransientError,
            "nan",
            id="not-a-number",
        ),
    ],
)
async def test_failures(
    provider: ElectricityPricesEntsoeService,
    aioclient_mock: AiohttpClientMocker,
    answer: dict[str, Any],
    error: type[ElectricityPricesApiClientError],
    message: str,
) -> None:
    """Only a refused token asks for a new one; everything else is tried again."""
    aioclient_mock.get(API, **answer)

    with pytest.raises(error, match=message):
        await _prices(provider)


@pytest.mark.unit
async def test_an_error_never_shows_the_token(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker, caplog: pytest.LogCaptureFixture
) -> None:
    """The token is part of the address, which some errors of the HTTP library quote."""
    address = URL(API).with_query(securityToken=TOKEN)
    aioclient_mock.get(API, exc=aiohttp.InvalidURL(address))

    with pytest.raises(ElectricityPricesApiClientUnreachableError) as caught:
        await _prices(provider)
    logging.getLogger(__name__).error("failed", exc_info=caught.value)

    assert TOKEN not in str(caught.value)
    assert TOKEN not in caplog.text


@pytest.mark.unit
@pytest.mark.parametrize("error", [TimeoutError, aiohttp.ConnectionTimeoutError, aiohttp.ClientConnectionError])
async def test_the_original_error_does_not_go_on(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker, error: type[Exception]
) -> None:
    """Its text would be in the traceback."""
    aioclient_mock.get(API, exc=error(f"{API}?securityToken={TOKEN}"))

    with pytest.raises(ElectricityPricesApiClientUnreachableError) as caught:
        await _prices(provider)

    assert TOKEN not in "".join(format_exception(caught.value))


@pytest.mark.unit
async def test_a_refusal_that_repeats_the_token(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker
) -> None:
    """The reason goes into the log, the token in it does not."""
    aioclient_mock.get(API, status=400, text=REFUSED.replace("Delivered", f"securityToken={TOKEN}"))

    with pytest.raises(ElectricityPricesApiClientTransientError, match=r"securityToken=\*\*\*") as caught:
        await _prices(provider)

    assert TOKEN not in "".join(format_exception(caught.value))


@pytest.mark.unit
def test_every_currency_has_a_unit() -> None:
    """One without would be shown as euro."""
    assert {zone.currency for zone in ZONES.values()} <= CURRENCY_INFO.keys() & CURRENCY_NAMES.keys()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("timezone", "quarters"), [("Europe/Lisbon", 92), ("Europe/Dublin", 92), ("Europe/Madrid", 96), ("Europe/Riga", 96)]
)
def test_tomorrow_is_complete_when_its_auction_is(timezone: str, quarters: int) -> None:
    """West of Central Europe, the last hour of a day comes with the next auction."""
    local = ZoneInfo(timezone)
    clock = ElectricityPricesTimeService(TODAY.astimezone(local).replace(hour=14), home_timezone=local)
    start, midnight = clock.get_home_day_boundaries(1)
    prices = [{"startsAt": start + index * QUARTER} for index in range(quarters)]

    assert get_tomorrow_coverage({"priceInfo": prices}, time=clock) == (quarters, "full")
    assert get_tomorrow_coverage({"priceInfo": prices[:-1]}, time=clock) == (quarters - 1, "partial")
    assert get_market_day_end(midnight).astimezone(UTC) == (start + quarters * QUARTER).astimezone(UTC)


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
async def test_setup_asks_for_a_token_and_a_zone(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A source can have both, unlike the ones before."""
    flow = hass.config_entries.flow
    hass.config.country = "ES"
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert result["step_id"] == "zones"
    [key] = result["data_schema"].schema
    assert key.description == {"suggested_value": ["ES"]}
    result = await flow.async_configure(result["flow_id"], {"homes": ["ES"]})
    result = await answer_fees(flow, await flow.async_configure(result["flow_id"], {"service_1": "entsoe"}))
    assert result["step_id"] == "service_entsoe"
    assert result["description_placeholders"]["entsoe_mail"] == "transparency@entsoe.eu"

    aioclient_mock.get(API, status=401)
    result = await flow.async_configure(result["flow_id"], {"security_token": "wrong"})
    assert result["errors"] == {"base": "auth"}

    aioclient_mock.clear_requests()
    start = TODAY - timedelta(days=6)
    aioclient_mock.get(API, text=document(series({1: 100.0}, start=start)))
    result = await answer_fees(flow, await flow.async_configure(result["flow_id"], {"security_token": TOKEN}))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get("sensor.spain_current_electricity_price")
    assert state is not None
    assert float(state.state) == 10.0
    assert state.attributes["attribution"].endswith("ENTSO-E Transparency Platform")
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.integration
async def test_a_new_token_replaces_the_old_one(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """After ENTSO-E refused the stored one."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="exchange_public",
        data={
            "provider": "exchange",
            "services": ["entsoe"],
            "security_token": "old",
            "account_id": "public",
            "account_name": "",
        },
    )
    entry.add_to_hass(hass)
    aioclient_mock.get(API, text=NO_DATA)

    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_entsoe"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"security_token": TOKEN})

    assert result["reason"] == "reauth_successful"
    assert entry.data["security_token"] == TOKEN
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.unit
async def test_a_range_over_the_repeated_hour_is_not_empty(
    provider: ElectricityPricesEntsoeService, aioclient_mock: AiohttpClientMocker
) -> None:
    """02:30 in summer time is before 02:15 in winter time, though the clock says otherwise."""
    aioclient_mock.get(API, text=NO_DATA)
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)

    assert await _prices(provider, start=start, end=start.replace(minute=15, fold=1)) == []
