"""SMARD, Energy-Charts as its reserve and the exchange rates, against answers in the form each of them sends."""

import asyncio
import contextlib
from datetime import UTC, date, datetime, time, timedelta
import re
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    ElectricityPricesExchangeProvider,
    ElectricityPricesSmardService,
)
from custom_components.electricity_prices.api.exchange_rate import parse_rates
from custom_components.electricity_prices.api.smard.zones import SMARD_IDS
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .conftest import home_subentry

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
TOMORROW = TODAY + timedelta(days=1)
MONDAY = datetime(2026, 12, 28, tzinfo=BERLIN)

ENERGY_CHARTS = "https://api.energy-charts.info/price"
SMARD = "https://www.smard.de/app/chart_data"
ECB = "https://data-api.ecb.europa.eu/service/data/EXR"


def _milliseconds(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def energy_charts_answer(start: datetime, prices: list[float | None], step: int = 900) -> dict[str, Any]:
    """Return an answer of Energy-Charts."""
    first = int(start.timestamp())
    return {
        "license_info": "CC BY 4.0 (creativecommons.org/licenses/by/4.0) from Bundesnetzagentur | SMARD.de",
        "unix_seconds": [first + step * index for index in range(len(prices))],
        "price": prices,
        "unit": "EUR / MWh",
        "deprecated": False,
    }


def mock_smard(
    aioclient_mock: AiohttpClientMocker,
    zone: str,
    weeks: dict[datetime, list[list[Any]]],
    resolution: str = "quarterhour",
) -> None:
    """Serve weekly files and their index."""
    number = SMARD_IDS[zone]
    aioclient_mock.get(
        f"{SMARD}/{number}/DE/index_{resolution}.json", json={"timestamps": [_milliseconds(week) for week in weeks]}
    )
    for week, series in weeks.items():
        aioclient_mock.get(
            f"{SMARD}/{number}/DE/{number}_DE_{resolution}_{_milliseconds(week)}.json", json={"series": series}
        )


def serve_smard(
    aioclient_mock: AiohttpClientMocker,
    first: datetime,
    prices: list[float | None],
    *,
    release: asyncio.Event | None = None,
) -> None:
    """
    Serve quarter-hourly prices from a moment on as the weekly files of SMARD, the same for every zone.

    Energy-Charts, the reserve, has nothing unless a test registers an answer of its own first. With `release`, no
    answer of SMARD arrives before it is set.
    """
    values = {first.astimezone(UTC) + timedelta(minutes=15 * index): price for index, price in enumerate(prices)}
    last = max(values, default=first.astimezone(UTC))

    async def respond(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        if release:
            await release.wait()
        name = url.path.rpartition("/")[2].removesuffix(".json")
        if name.startswith("index_"):
            weeks = []
            day = first.astimezone(BERLIN).date()
            monday = datetime.combine(day - timedelta(days=day.weekday()), time(), BERLIN)
            while monday <= last and name == "index_quarterhour":
                weeks.append(_milliseconds(monday))
                monday += timedelta(days=7)
            return AiohttpClientMockResponse(method, url, json={"timestamps": weeks})
        start = datetime.fromtimestamp(int(name.rpartition("_")[2]) / 1000, UTC)
        end = datetime.combine(start.astimezone(BERLIN).date() + timedelta(days=7), time(), BERLIN).astimezone(UTC)
        series = []
        while start < end:
            series.append([_milliseconds(start), values.get(start)])
            start += timedelta(minutes=15)
        return AiohttpClientMockResponse(method, url, json={"series": series})

    aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), side_effect=respond)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(first, []))


class _Clock:
    """The real time, as far as the source knows."""

    def __init__(self) -> None:
        self.now = TODAY + timedelta(hours=14)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    """Afternoon of 2026-12-29."""
    return _Clock()


@pytest.fixture
async def provider(
    hass: HomeAssistant, clock: _Clock, aioclient_mock: AiohttpClientMocker
) -> ElectricityPricesSmardService:
    """The source, set up without credentials on a session that reaches nobody."""
    return ElectricityPricesSmardService({}, session=async_get_clientsession(hass), user_agent="Test/1.0", now=clock)


def _called(aioclient_mock: AiohttpClientMocker) -> list[str]:
    return [str(call[1].host) for call in aioclient_mock.mock_calls]


def _values(start: datetime, prices: list[float | None]) -> list[list[Any]]:
    """Return the series of a weekly file from a moment on."""
    return [[_milliseconds(start + timedelta(minutes=15 * index)), price] for index, price in enumerate(prices)]


@pytest.mark.unit
async def test_prices_are_per_kilowatt_hour_and_gaps_stay_gaps(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """A price that neither has is left out, and the one after it stays in its place."""
    mock_smard(aioclient_mock, "DE-LU", {MONDAY: _values(TODAY, [30.96, None, -5.0])})
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, []))

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(minutes=45))

    assert [(price.start, price.total, price.energy, price.delivered_by) for price in prices] == [
        (TODAY, 0.03096, 0.03096, None),
        (TODAY + timedelta(minutes=30), -0.005, -0.005, None),
    ]
    assert aioclient_mock.mock_calls[0][3]["User-Agent"] == "Test/1.0"


@pytest.mark.unit
async def test_energy_charts_costs_nothing_while_smard_has_everything(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_smard(aioclient_mock, "DE-LU", {MONDAY: _values(TODAY, [10.0] * 96)})

    await provider.async_get_prices(ZONES["DE-LU"], TODAY, TOMORROW)

    assert set(_called(aioclient_mock)) == {"www.smard.de"}


@pytest.mark.unit
async def test_energy_charts_fills_what_smard_left_out(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_smard(aioclient_mock, "DE-LU", {MONDAY: _values(TODAY, [10.0, None, 30.0])})
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [99.0, 20.0, 99.0]))

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(minutes=45))

    # What SMARD has stays, only the gap comes from Energy-Charts, and says so
    assert [(price.total, price.delivered_by) for price in prices] == [
        (0.01, None),
        (0.02, "energy_charts"),
        (0.03, None),
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("hour", "published", "asked"),
    [
        pytest.param(12, 96, False, id="tomorrow-not-published"),
        pytest.param(15, 96, True, id="tomorrow-overdue"),
        pytest.param(12, 97, True, id="tomorrow-partly-there"),
        pytest.param(12, 95, True, id="today-lacks-its-end"),
        pytest.param(15, 192, False, id="both-complete"),
    ],
)
async def test_which_missing_quarter_hours_energy_charts_is_asked_for(
    provider: ElectricityPricesSmardService,
    aioclient_mock: AiohttpClientMocker,
    clock: _Clock,
    hour: int,
    published: int,
    asked: bool,
) -> None:
    clock.now = TODAY + timedelta(hours=hour)
    serve_smard(aioclient_mock, TODAY, [10.0] * published)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, []))

    await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(days=2))

    assert ("api.energy-charts.info" in _called(aioclient_mock)) is asked


@pytest.mark.unit
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"exc": TimeoutError()}, id="timeout"),
        pytest.param({"status": 503}, id="server-error"),
        pytest.param({"text": "<html>"}, id="no-json"),
        pytest.param({"json": {"timestamps": ["x"]}}, id="unknown-form"),
    ],
)
async def test_energy_charts_stands_in(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, failure: dict[str, Any]
) -> None:
    """Whatever goes wrong at SMARD."""
    aioclient_mock.get(f"{SMARD}/4169/DE/index_quarterhour.json", **failure)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [10.0] * 96))

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TOMORROW)

    assert {price.delivered_by for price in prices} == {"energy_charts"}
    assert len(prices) == 96


@pytest.mark.unit
@pytest.mark.parametrize(
    ("failure", "gap", "pause"),
    [
        pytest.param({"exc": TimeoutError()}, "tomorrow", timedelta(days=1), id="only-tomorrow-lacks"),
        pytest.param({"exc": TimeoutError()}, "today", timedelta(hours=1), id="today-lacks"),
        pytest.param({"exc": TimeoutError()}, "smard-down", timedelta(hours=1), id="smard-down"),
        pytest.param(
            {"status": 429, "headers": {"Retry-After": "60"}}, "today", timedelta(hours=1), id="short-rate-limit"
        ),
        pytest.param(
            {"status": 429, "headers": {"Retry-After": "7200"}}, "today", timedelta(hours=2), id="long-rate-limit"
        ),
    ],
)
async def test_how_long_energy_charts_is_left_alone(
    provider: ElectricityPricesSmardService,
    aioclient_mock: AiohttpClientMocker,
    clock: _Clock,
    failure: dict[str, Any],
    gap: str,
    pause: timedelta,
) -> None:
    """Longer while nothing is missing that is needed now."""
    aioclient_mock.get(ENERGY_CHARTS, **failure)
    if gap == "smard-down":
        aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    else:
        # Today complete or not, and tomorrow begun
        today = [20.0] * 96 if gap == "tomorrow" else [20.0]
        serve_smard(aioclient_mock, TODAY, [*today, *[None] * (96 - len(today)), 20.0])

    for wait in (timedelta(), pause - timedelta(seconds=1), timedelta(seconds=1)):
        clock.now += wait
        with contextlib.suppress(ElectricityPricesApiClientError):
            await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(days=2))

    assert _called(aioclient_mock).count("api.energy-charts.info") == 2


@pytest.mark.unit
async def test_both_down_is_an_outage(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """The coordinator then keeps the prices it has and tries again."""
    aioclient_mock.get(ENERGY_CHARTS, exc=TimeoutError())
    aioclient_mock.get(f"{SMARD}/4169/DE/index_quarterhour.json", exc=TimeoutError())

    with pytest.raises(ElectricityPricesApiClientUnreachableError):
        await provider.async_get_prices(ZONES["DE-LU"], TODAY, TOMORROW)


@pytest.mark.unit
async def test_smard_has_hours_before_the_change_to_quarter_hours(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """A range across the change reads both series."""
    change = datetime(2025, 10, 1, tzinfo=BERLIN)
    week = datetime(2025, 9, 29, tzinfo=BERLIN)
    aioclient_mock.get(ENERGY_CHARTS, status=500)
    mock_smard(aioclient_mock, "DE-LU", {week: [[_milliseconds(change - timedelta(hours=1)), 40.0]]}, "hour")
    mock_smard(aioclient_mock, "DE-LU", {week: [[_milliseconds(change), 50.0]]})

    prices = await provider.async_get_prices(ZONES["DE-LU"], change - timedelta(days=1), change + timedelta(days=1))

    assert [(price.end - price.start, price.total) for price in prices] == [
        (timedelta(hours=1), 0.04),
        (timedelta(minutes=15), 0.05),
    ]


@pytest.mark.unit
async def test_a_delivery_day_has_the_rate_from_before_its_auction(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """The 27th was a Sunday, so today still has the rate of the 24th; tomorrow has that of the 28th."""
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [100.0, *[None] * 95, 100.0]))
    aioclient_mock.get(
        f"{ECB}/D.SEK.EUR.SP00.A",
        text=(
            "KEY,FREQ,CURRENCY,TIME_PERIOD,OBS_VALUE\n"
            "EXR.D.SEK.EUR.SP00.A,D,SEK,2026-12-24,11\n"
            "EXR.D.SEK.EUR.SP00.A,D,SEK,2026-12-28,12\n"
        ),
    )
    mock_smard(aioclient_mock, "SE4", {TODAY: []})
    home = ZONES["SE4"]

    for _ in range(2):
        prices = await provider.async_get_prices(home, TODAY, TOMORROW + timedelta(days=1))
        assert [price.total for price in prices] == [1.1, 1.2]

    assert home.currency == "SEK"
    assert _called(aioclient_mock).count("data-api.ecb.europa.eu") == 1, "rates once fetched are kept"


@pytest.mark.unit
async def test_without_a_rate_there_is_no_price(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """A price in the wrong currency would be worse than none."""
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [100.0]))
    aioclient_mock.get(f"{ECB}/D.SEK.EUR.SP00.A", text="KEY,TIME_PERIOD,OBS_VALUE\n")

    mock_smard(aioclient_mock, "SE4", {TODAY: []})
    home = ZONES["SE4"]
    for _ in range(2):
        with pytest.raises(ElectricityPricesApiClientTransientError, match="No exchange rate"):
            await provider.async_get_prices(home, TODAY, TOMORROW)

    assert _called(aioclient_mock).count("data-api.ecb.europa.eu") == 2, "an answer without rates is asked for again"


@pytest.mark.unit
async def test_an_older_rate_does_not_stand_in_for_an_empty_answer(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """Prices of tomorrow would stay in the pool with the wrong rate."""
    mock_smard(aioclient_mock, "SE4", {TODAY: []})
    home = ZONES["SE4"]
    url = f"{ECB}/D.SEK.EUR.SP00.A"
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [100.0, *[None] * 95, 100.0]))
    aioclient_mock.get(url, text="TIME_PERIOD,OBS_VALUE\n2026-12-24,11\n")
    await provider.async_get_prices(home, TODAY, TOMORROW)

    aioclient_mock.clear_requests()
    mock_smard(aioclient_mock, "SE4", {TODAY: []})
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TOMORROW, [100.0]))
    aioclient_mock.get(url, text="TIME_PERIOD,OBS_VALUE\n")
    with pytest.raises(ElectricityPricesApiClientTransientError, match="No exchange rate"):
        await provider.async_get_prices(home, TOMORROW, TOMORROW + timedelta(days=1))

    aioclient_mock.clear_requests()
    mock_smard(aioclient_mock, "SE4", {TODAY: []})
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TOMORROW, [100.0]))
    aioclient_mock.get(url, text="TIME_PERIOD,OBS_VALUE\n2026-12-24,11\n2026-12-28,12\n")
    [price] = await provider.async_get_prices(home, TOMORROW, TOMORROW + timedelta(days=1))
    assert price.total == 1.2


@pytest.mark.unit
@pytest.mark.parametrize("body", ["<html>", "[]", '{"timestamps": ["x"]}'])
async def test_an_unreadable_stand_in_is_an_outage_too(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, body: str
) -> None:
    """Only this kind of error lets the pool go on with the prices it has."""
    aioclient_mock.get(ENERGY_CHARTS, exc=TimeoutError())
    aioclient_mock.get(f"{SMARD}/4169/DE/index_quarterhour.json", text=body)

    with pytest.raises(ElectricityPricesApiClientTransientError, match="SMARD"):
        await provider.async_get_prices(ZONES["DE-LU"], TODAY, TOMORROW)


@pytest.mark.unit
def test_unreadable_rates_are_an_outage_too() -> None:
    """A maintenance page is no reason to give up the prices that are there."""
    with pytest.raises(ElectricityPricesApiClientTransientError, match="Central Bank"):
        parse_rates("<html>\n<body>\n")


@pytest.mark.unit
def test_a_day_without_a_rate_is_left_out() -> None:
    """The bank lists some holidays with an empty value."""
    assert parse_rates("TIME_PERIOD,OBS_VALUE\n2026-12-25,\n2026-12-28,11.5\n") == {date(2026, 12, 28): 11.5}


@pytest.mark.unit
async def test_smard_takes_a_range_over_the_repeated_hour(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    """02:30 in summer time is before 02:15 in winter time, though the clock says otherwise."""
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)
    week = datetime(2026, 10, 19, tzinfo=BERLIN)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(start, []))
    mock_smard(aioclient_mock, "DE-LU", {week: [[_milliseconds(start), 10.0]]})

    prices = await provider.async_get_prices(ZONES["DE-LU"], start, start.replace(minute=15, fold=1))

    assert [price.total for price in prices] == [0.01]


@pytest.mark.unit
async def test_a_range_over_the_repeated_hour_is_not_empty(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker
) -> None:
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(start, [100.0]))
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(start, []))
    mock_smard(aioclient_mock, "DE-LU", {})

    prices = await provider.async_get_prices(ZONES["DE-LU"], start, start.replace(minute=15, fold=1))

    assert [price.total for price in prices] == [0.1]


@pytest.mark.unit
async def test_a_day_costs_an_index_and_a_file_until_tomorrow_is_due(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, clock: _Clock
) -> None:
    """What a file has is kept; it is asked for again once tomorrow can be there, and not every time."""
    provider._smard.jitter = timedelta(minutes=5)  # noqa: SLF001 - Drawn anew for each instance.
    serve_smard(aioclient_mock, TODAY, [10.0] * 96)
    aioclient_mock.get(ENERGY_CHARTS, exc=TimeoutError())
    home = ZONES["DE-LU"]

    for hour in (0, 6, 12):
        clock.now = TODAY + timedelta(hours=hour)
        await provider.async_get_prices(home, TODAY, TOMORROW)
        await provider.async_get_prices(home, TODAY, TOMORROW + timedelta(days=1))
    assert aioclient_mock.call_count == 2, "nothing is due before 13:00"

    clock.now = TODAY + timedelta(hours=13, minutes=4)
    await provider.async_get_prices(home, TODAY, TOMORROW + timedelta(days=1))
    assert aioclient_mock.call_count == 2, "the instance waits a little longer"

    for minute in (5, 9, 15):
        clock.now = TODAY + timedelta(hours=13, minutes=minute)
        await provider.async_get_prices(home, TODAY, TOMORROW + timedelta(days=1))
    assert _called(aioclient_mock).count("www.smard.de") == 4, "once, and again ten minutes later"


@pytest.mark.unit
async def test_the_attribution_names_energy_charts_only_for_what_it_delivered() -> None:
    data = {"services": ["smard"]}

    assert ElectricityPricesExchangeProvider.credit(data) == "Bundesnetzagentur | SMARD.de (CC BY 4.0)"
    assert ElectricityPricesExchangeProvider.extra_credits(frozenset({"smard"})) == []
    assert ElectricityPricesExchangeProvider.extra_credits(frozenset({"energy_charts"})) == ["Energy-Charts.info"]


@pytest.mark.unit
def test_an_entry_from_before_the_rename_still_finds_its_service() -> None:
    assert ElectricityPricesExchangeProvider.chosen({"services": ["energy_charts", "entsoe"]}) == ["smard", "entsoe"]


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
async def test_the_reserve_is_named_where_it_delivered(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """In the attribution of the entities and, for each day, in the diagnostics."""
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(datetime(2026, 12, 23, tzinfo=BERLIN), [100.0] * 672))
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="exchange_public",
        data={"provider": "exchange", "services": ["energy_charts"], "account_id": "public", "account_name": ""},
        subentries_data=[home_subentry(home_id="DE-LU", home={"timezone": "Europe/Berlin", "country": "DE"})],
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    [price] = [
        state for state in hass.states.async_all("sensor") if state.entity_id.endswith("current_electricity_price")
    ]
    assert price.attributes["attribution"].endswith("SMARD.de (CC BY 4.0); Energy-Charts.info")
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["services"] == ["smard"], "also for an entry that names the service by its old key"
    assert diagnostics["homes"][0]["delivered_by"]["2026-12-29"] == ["energy_charts"]
    await hass.config_entries.async_unload(entry.entry_id)


def _publishing(aioclient_mock: AiohttpClientMocker, first: datetime, prices: list[float | None]) -> None:
    """Let SMARD serve other prices from now on; what was asked before is kept by the client."""
    aioclient_mock.clear_requests()
    serve_smard(aioclient_mock, first, prices)


@pytest.mark.unit
async def test_an_old_gap_does_not_delay_tomorrow(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, clock: _Clock
) -> None:
    """The last quarter hour of today is missing for good; tomorrow is still looked for every ten minutes."""
    provider._smard.jitter = timedelta()  # noqa: SLF001 - Drawn anew for each instance.
    today: list[float | None] = [10.0] * 95 + [None]
    home = ZONES["DE-LU"]
    end = TOMORROW + timedelta(days=1)

    _publishing(aioclient_mock, TODAY, today)
    for hour, minute in ((12, 0), (13, 0)):
        clock.now = TODAY.replace(hour=hour, minute=minute)
        await provider.async_get_prices(home, TODAY, end)

    _publishing(aioclient_mock, TODAY, today + [20.0] * 96)
    clock.now = TODAY.replace(hour=13, minute=15)
    prices = await provider.async_get_prices(home, TODAY, end)

    assert len(prices) == 95 + 96


@pytest.mark.unit
async def test_the_week_in_which_the_clocks_go_back(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, clock: _Clock
) -> None:
    """It has 169 hours, and the next one is looked for when it is due."""
    provider._smard.jitter = timedelta()  # noqa: SLF001 - Drawn anew for each instance.
    sunday = datetime(2026, 10, 25, tzinfo=BERLIN)
    monday = datetime(2026, 10, 26, tzinfo=BERLIN)
    home = ZONES["DE-LU"]
    end = monday + timedelta(days=1)

    _publishing(aioclient_mock, sunday, [10.0] * 100)
    clock.now = sunday.replace(hour=12)
    await provider.async_get_prices(home, sunday, end)

    _publishing(aioclient_mock, sunday, [10.0] * 100 + [20.0] * 96)
    clock.now = sunday.replace(hour=13, minute=10)
    prices = await provider.async_get_prices(home, sunday, end)

    assert len(prices) == 100 + 96


@pytest.mark.unit
async def test_a_failing_smard_is_asked_less_and_less(
    provider: ElectricityPricesSmardService, aioclient_mock: AiohttpClientMocker, clock: _Clock
) -> None:
    """Also with several homes of a zone, which ask one after another."""
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    aioclient_mock.get(ENERGY_CHARTS, status=500)
    home = ZONES["DE-LU"]

    async def ask_after(minutes: int) -> int:
        clock.now += timedelta(minutes=minutes)
        for _ in range(3):
            with pytest.raises(ElectricityPricesApiClientCommunicationError):
                await provider.async_get_prices(home, TODAY, TOMORROW)
        return _called(aioclient_mock).count("www.smard.de")

    assert [await ask_after(each) for each in (0, 9, 1, 19, 1, 39, 1, 59, 1)] == [1, 1, 2, 2, 3, 3, 4, 4, 5]
