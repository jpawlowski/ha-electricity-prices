"""Energy-Charts, SMARD and the exchange rates, against answers in the form each of them sends."""

from datetime import date, datetime, timedelta
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    ElectricityPricesEnergyChartsService,
)
from custom_components.electricity_prices.api.energy_charts.client import parse_prices
from custom_components.electricity_prices.api.energy_charts.smard import async_get_smard_prices
from custom_components.electricity_prices.api.energy_charts.zones import SMARD_IDS
from custom_components.electricity_prices.api.exchange_rate import parse_rates
from custom_components.electricity_prices.api.zones import ZONES
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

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
) -> ElectricityPricesEnergyChartsService:
    """The source, set up without credentials on a session that reaches nobody."""
    return ElectricityPricesEnergyChartsService(
        {}, session=async_get_clientsession(hass), user_agent="Test/1.0", now=clock
    )


def _called(aioclient_mock: AiohttpClientMocker) -> list[str]:
    return [str(call[1].host) for call in aioclient_mock.mock_calls]


@pytest.mark.unit
async def test_prices_are_per_kilowatt_hour_and_gaps_stay_gaps(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
) -> None:
    """A price that neither source has is left out, and the one after it stays in its place."""
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [30.96, None, -5.0, 12.5]))
    mock_smard(aioclient_mock, "DE-LU", {TODAY: [[_milliseconds(TODAY + timedelta(minutes=15)), None]]})

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(minutes=45))

    assert [(price.start, price.total, price.energy, price.level) for price in prices] == [
        (TODAY, 0.03096, 0.03096, None),
        (TODAY + timedelta(minutes=30), -0.005, -0.005, None),
    ]
    assert all(price.end - price.start == timedelta(minutes=15) for price in prices)
    (_, url, _, headers) = aioclient_mock.mock_calls[0]
    assert dict(url.query) == {"bzn": "DE-LU", "start": "2026-12-29", "end": "2026-12-29"}
    assert headers["User-Agent"] == "Test/1.0"


@pytest.mark.unit
async def test_smard_fills_what_energy_charts_left_out(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
) -> None:
    gap = TODAY + timedelta(minutes=15)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [10.0, None, 30.0]))
    mock_smard(aioclient_mock, "DE-LU", {TODAY: [[_milliseconds(TODAY), 99.0], [_milliseconds(gap), 20.0]]})

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(minutes=45))

    # What Energy-Charts has stays, only the gap comes from SMARD
    assert [price.total for price in prices] == [0.01, 0.02, 0.03]


@pytest.mark.unit
async def test_a_failing_smard_is_no_error_while_energy_charts_delivers(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [10.0, None, 30.0]))
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/.*"), status=500)

    prices = await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(minutes=45))

    assert [price.total for price in prices] == [0.01, 0.03]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("published", "asked"),
    [
        pytest.param(96, False, id="tomorrow-not-published"),
        pytest.param(97, True, id="tomorrow-partly-there"),
        pytest.param(95, True, id="today-lacks-its-end"),
        pytest.param(192, False, id="both-complete"),
    ],
)
async def test_which_missing_quarter_hours_smard_is_asked_for(
    provider: ElectricityPricesEnergyChartsService,
    aioclient_mock: AiohttpClientMocker,
    published: int,
    asked: bool,
) -> None:
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(TODAY, [10.0] * published))
    mock_smard(aioclient_mock, "DE-LU", {TODAY: []})

    await provider.async_get_prices(ZONES["DE-LU"], TODAY, TODAY + timedelta(days=2))

    assert ("www.smard.de" in _called(aioclient_mock)) is asked


@pytest.mark.unit
def test_three_missing_quarter_hours_are_not_taken_for_an_hour() -> None:
    answer = energy_charts_answer(TODAY, [1.0, 2.0, 3.0, None, None, None, 7.0])
    answer["unix_seconds"] = [second for index, second in enumerate(answer["unix_seconds"]) if index not in (3, 4, 5)]
    answer["price"] = [price for price in answer["price"] if price is not None]

    prices = parse_prices(json.dumps(answer))

    assert [end - start for start, end, _ in prices] == [timedelta(minutes=15)] * 4


@pytest.mark.unit
def test_one_quarter_hour_tells_the_length_of_all() -> None:
    """Most of an answer can be missing, so the distances left say little."""
    answer = energy_charts_answer(TODAY, [1.0] * 4)
    answer["unix_seconds"] = [int((TODAY + timedelta(minutes=minute)).timestamp()) for minute in (0, 60, 120, 135)]

    prices = parse_prices(json.dumps(answer))

    assert [end - start for start, end, _ in prices] == [timedelta(minutes=15)] * 4


@pytest.mark.unit
def test_an_answer_across_the_change_keeps_both_lengths() -> None:
    change = datetime(2025, 10, 1, tzinfo=BERLIN)
    starts = [change - timedelta(hours=2), change - timedelta(hours=1)]
    starts += [change + timedelta(minutes=15 * index) for index in range(8)]
    answer = energy_charts_answer(TODAY, [1.0] * len(starts))
    answer["unix_seconds"] = [int(start.timestamp()) for start in starts]

    prices = parse_prices(json.dumps(answer))

    assert [(end - start) // timedelta(minutes=15) for start, end, _ in prices] == [4, 4] + [1] * 8


@pytest.mark.unit
def test_hourly_answers_keep_their_length() -> None:
    """Before October 2025 the auction had hours; the pool splits what is longer than a quarter hour."""
    prices = parse_prices(json.dumps(energy_charts_answer(TODAY, [1.0, 2.0], step=3600)))

    assert [end - start for start, end, _ in prices] == [timedelta(hours=1)] * 2


@pytest.mark.unit
@pytest.mark.parametrize(
    "failure",
    [
        pytest.param({"exc": TimeoutError()}, id="timeout"),
        pytest.param({"status": 503}, id="server-error"),
        pytest.param({"text": "<html>"}, id="no-json"),
        pytest.param({"json": {**energy_charts_answer(TODAY, [1.0]), "unit": "EUR / kWh"}}, id="another-unit"),
        pytest.param({"json": {**energy_charts_answer(TODAY, [1.0]), "unit": None}}, id="no-unit"),
        pytest.param({"json": energy_charts_answer(TODAY, [])}, id="nothing-yet"),
    ],
)
async def test_smard_stands_in(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker, failure: dict[str, Any]
) -> None:
    """Whatever goes wrong at Energy-Charts, the prices come from SMARD; only the files needed are read."""
    aioclient_mock.get(ENERGY_CHARTS, **failure)
    mock_smard(
        aioclient_mock,
        "DE-LU",
        {
            MONDAY - timedelta(days=14): [],
            MONDAY - timedelta(days=7): [[_milliseconds(MONDAY - timedelta(minutes=15)), 10.0]],
            MONDAY: [[_milliseconds(MONDAY), 20.0], [_milliseconds(MONDAY + timedelta(minutes=15)), None]],
        },
    )

    prices = await provider.async_get_prices(ZONES["DE-LU"], MONDAY - timedelta(hours=1), MONDAY + timedelta(hours=1))

    assert [(price.start, price.total) for price in prices] == [
        (MONDAY - timedelta(minutes=15), 0.01),
        (MONDAY, 0.02),
    ]
    assert _called(aioclient_mock).count("www.smard.de") == 3


@pytest.mark.unit
@pytest.mark.parametrize(
    ("failure", "pause"),
    [
        pytest.param({"status": 429, "headers": {"Retry-After": "120"}}, timedelta(minutes=2), id="rate-limit"),
        pytest.param({"exc": TimeoutError()}, timedelta(hours=1), id="timeout"),
    ],
)
async def test_energy_charts_is_left_alone_for_a_while(
    provider: ElectricityPricesEnergyChartsService,
    aioclient_mock: AiohttpClientMocker,
    clock: _Clock,
    failure: dict[str, Any],
    pause: timedelta,
) -> None:
    """A source that is down or limits us is not asked with every update, and gets its turn again."""
    aioclient_mock.get(ENERGY_CHARTS, **failure)
    mock_smard(aioclient_mock, "DE-LU", {MONDAY: [[_milliseconds(TODAY), 20.0]]})
    home = ZONES["DE-LU"]
    for wait in (timedelta(), pause - timedelta(seconds=1), timedelta(seconds=1)):
        clock.now += wait
        await provider.async_get_prices(home, TODAY, TOMORROW)

    assert _called(aioclient_mock).count("api.energy-charts.info") == 2


@pytest.mark.unit
async def test_both_down_is_an_outage(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
) -> None:
    """The coordinator then keeps the prices it has and tries again."""
    aioclient_mock.get(ENERGY_CHARTS, exc=TimeoutError())
    aioclient_mock.get(f"{SMARD}/4169/DE/index_quarterhour.json", exc=TimeoutError())

    with pytest.raises(ElectricityPricesApiClientUnreachableError):
        await provider.async_get_prices(ZONES["DE-LU"], TODAY, TOMORROW)


@pytest.mark.unit
async def test_smard_has_hours_before_the_change_to_quarter_hours(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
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
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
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
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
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
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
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
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker, body: str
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
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """02:30 in summer time is before 02:15 in winter time, though the clock says otherwise."""
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)
    week = datetime(2026, 10, 19, tzinfo=BERLIN)
    mock_smard(aioclient_mock, "DE-LU", {week: [[_milliseconds(start), 10.0]]})

    prices = await async_get_smard_prices(
        async_get_clientsession(hass), "Test/1.0", ZONES["DE-LU"], start, start.replace(minute=15, fold=1)
    )

    assert [price for _, _, price in prices] == [10.0]


@pytest.mark.unit
async def test_a_range_over_the_repeated_hour_is_not_empty(
    provider: ElectricityPricesEnergyChartsService, aioclient_mock: AiohttpClientMocker
) -> None:
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(start, [100.0]))
    mock_smard(aioclient_mock, "DE-LU", {})

    prices = await provider.async_get_prices(ZONES["DE-LU"], start, start.replace(minute=15, fold=1))

    assert [price.total for price in prices] == [0.1]
