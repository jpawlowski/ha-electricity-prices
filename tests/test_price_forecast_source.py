"""The forecast source, the derivation of the price to pay and which homes are offered a forecast."""

from datetime import UTC, datetime, timedelta
import json
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesEpexPredictorSource,
    normalize_server_url,
)
from custom_components.electricity_prices.api.epex_predictor.source import parse_forecast
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.logic.price.forecast import fit_price_link
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .conftest import make_home_config

BERLIN = ZoneInfo("Europe/Berlin")
START = datetime(2026, 12, 29, 10, tzinfo=UTC)
SERVER = "http://forecast.local:8000"


def forecast_answer(start: datetime, prices: list[float]) -> dict[str, Any]:
    """Return an answer in the form of the server, with invented prices per MWh from a moment on."""
    return {
        "prices": [
            {"startsAt": f"{start + timedelta(minutes=15 * index):%Y-%m-%dT%H:%M:%SZ}", "total": price}
            for index, price in enumerate(prices)
        ],
        "knownUntil": f"{start + timedelta(hours=1):%Y-%m-%dT%H:%M:%SZ}",
    }


def _source(hass: HomeAssistant) -> ElectricityPricesEpexPredictorSource:
    return ElectricityPricesEpexPredictorSource(
        SERVER, session=async_get_clientsession(hass), user_agent="test", now=dt_util.utcnow
    )


async def test_prices_come_per_kwh_for_the_region(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The zone of Germany is the region DE, and a price per MWh becomes one per kWh."""
    aioclient_mock.get(f"{SERVER}/prices", json=forecast_answer(START, [80.0, -12.5]))

    intervals = await _source(hass).async_get_forecast(ZONES["DE-LU"])

    assert [(each.start, each.total, each.energy) for each in intervals] == [
        (START, 0.08, 0.08),
        (START + timedelta(minutes=15), -0.0125, -0.0125),
    ]
    url = aioclient_mock.mock_calls[0][1]
    assert dict(url.query) == {"region": "DE", "unit": "EUR_PER_MWH", "timezone": "UTC"}


async def test_a_zone_with_its_own_currency(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The last rate of the European Central Bank converts it."""
    aioclient_mock.get(f"{SERVER}/prices", json=forecast_answer(START, [100.0]))
    aioclient_mock.get(
        "https://data-api.ecb.europa.eu/service/data/EXR/D.DKK.EUR.SP00.A",
        text="TIME_PERIOD,OBS_VALUE\n2026-12-23,7.5\n",
    )

    [interval] = await _source(hass).async_get_forecast(ZONES["DK1"])

    assert interval.total == pytest.approx(0.75)


@pytest.mark.parametrize(
    "answer",
    [
        pytest.param({"prices": []}, id="empty"),
        pytest.param({"detail": "no"}, id="other form"),
        pytest.param({"prices": [{"startsAt": "2026-12-29T10:00:00", "total": 1}]}, id="no offset"),
        pytest.param({"prices": [{"startsAt": "2026-12-29T10:00:00Z", "total": None}]}, id="no number"),
        pytest.param({"prices": [{"startsAt": "2026-12-29T10:00:00Z", "total": 10**400}]}, id="too large a number"),
        pytest.param({"prices": [{"startsAt": "2026-12-29T10:05:00Z", "total": 1}]}, id="off the quarter hour"),
        pytest.param({"prices": [{"startsAt": "2026-12-29T10:00:00Z", "total": 1}] * 2}, id="the same time twice"),
        pytest.param(
            {"prices": [{"startsAt": f"2026-12-29T{hour}:00:00Z", "total": 1} for hour in (11, 10)]},
            id="times out of order",
        ),
    ],
)
def test_an_answer_in_an_unknown_form(answer: dict[str, Any]) -> None:
    """It is an error, not a forecast of nothing."""
    with pytest.raises(ElectricityPricesApiClientTransientError):
        parse_forecast(json.dumps(answer))


def test_hourly_prices_cover_their_quarter_hours() -> None:
    """A price lasts until the next one where that is an hour later, the last one as long as the one before."""
    answer = {"prices": [{"startsAt": f"2026-12-29T{hour}:00:00Z", "total": hour} for hour in (10, 11)]}

    spot = parse_forecast(json.dumps(answer))

    assert [price for _, _, price in spot] == [10] * 4 + [11] * 4
    assert [start.minute for start, _, _ in spot] == [0, 15, 30, 45] * 2
    assert all(end - start == timedelta(minutes=15) for start, end, _ in spot)


def test_a_broken_answer_stays_out_of_the_log() -> None:
    """The error names the kind and the place, not what the server sent."""
    answer = {"prices": [{"startsAt": "2026-12-29T10:00:00Z", "total": 1}, {"startsAt": "secret", "total": 1}]}

    with pytest.raises(ElectricityPricesApiClientTransientError) as error:
        parse_forecast(json.dumps(answer))

    assert "ValueError after 1 prices" in str(error.value)
    assert "secret" not in str(error.value)
    assert error.value.__cause__ is None


async def test_an_answer_that_is_not_text(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """It is an error of the source like any other."""
    aioclient_mock.get(f"{SERVER}/prices", content=b"\xff\xfe\xfa")

    with pytest.raises(ElectricityPricesApiClientCommunicationError):
        await _source(hass).async_get_forecast(ZONES["AT"])


@pytest.mark.parametrize("asked", ["999999999999999", "9" * 5000])
async def test_a_wait_of_more_than_a_day(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, asked: str) -> None:
    """It is limited to a day."""
    aioclient_mock.get(f"{SERVER}/prices", status=429, headers={"Retry-After": asked})

    with pytest.raises(ElectricityPricesApiClientRateLimitError) as error:
        await _source(hass).async_get_forecast(ZONES["AT"])

    assert error.value.retry_after == 86400


async def test_a_refusal_holds_for_every_source_of_the_server(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """A reload creates a new source; the server still wants its rest. Another server is another matter."""
    aioclient_mock.get(f"{SERVER}/prices", status=429, headers={"Retry-After": "7200"})
    aioclient_mock.get("http://other/prices", json=forecast_answer(START, [1.0]))
    with pytest.raises(ElectricityPricesApiClientRateLimitError):
        await _source(hass).async_get_forecast(ZONES["AT"])

    with pytest.raises(ElectricityPricesApiClientRateLimitError):
        await _source(hass).async_get_forecast(ZONES["AT"])
    other = ElectricityPricesEpexPredictorSource(
        "http://other", session=async_get_clientsession(hass), user_agent="test", now=dt_util.utcnow
    )
    assert await other.async_get_forecast(ZONES["AT"])
    assert aioclient_mock.call_count == 2

    freezer.tick(timedelta(hours=2))
    with pytest.raises(ElectricityPricesApiClientRateLimitError):
        await _source(hass).async_get_forecast(ZONES["AT"])
    assert aioclient_mock.call_count == 3


async def test_too_many_requests(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The waiting time of the server is kept."""
    aioclient_mock.get(f"{SERVER}/prices", status=429, headers={"Retry-After": "7200"})

    with pytest.raises(ElectricityPricesApiClientRateLimitError) as error:
        await _source(hass).async_get_forecast(ZONES["AT"])

    assert error.value.retry_after == 7200


@pytest.mark.parametrize(
    ("entered", "address"),
    [
        (" https://Example.org/ ", "https://example.org"),
        ("HTTP://192.168.1.20:8000", "http://192.168.1.20:8000"),
        ("http://host/forecast/", "http://host/forecast"),
    ],
)
def test_a_server_address(entered: str, address: str) -> None:
    """One form of it is stored."""
    assert normalize_server_url(entered) == address


@pytest.mark.parametrize(
    "entered",
    [
        "example.org",
        "ftp://example.org",
        "http://user:secret@example.org",
        "http://example.org?key=1",
        "http://example.org#x",
        "http://example.org:port",
        "http://",
    ],
)
def test_no_server_address(entered: str) -> None:
    """Only http and https, and nothing secret in it."""
    with pytest.raises(ValueError, match=r".+"):
        normalize_server_url(entered)


def _samples(
    days: int, amount: Any, factor: float = 1.19, *, first: datetime = datetime(2026, 12, 25, tzinfo=BERLIN)
) -> list[tuple[datetime, float, float]]:
    samples = []
    for index in range(days * 96):
        moment = first + timedelta(minutes=15 * index)
        exchange = 0.05 + 0.02 * (index // 96) + 0.001 * (index % 7) - (0.2 if index % 50 == 0 else 0)
        samples.append((moment, exchange, round(factor * exchange + amount(moment), 4)))
    return samples


def test_the_price_of_a_source_with_finished_prices() -> None:
    """VAT on the exchange price plus a fee that is higher in the evening, also for negative prices."""
    link = fit_price_link(_samples(4, lambda moment: 0.25 if 17 <= moment.hour < 20 else 0.15))

    assert link is not None
    assert link.factor == pytest.approx(1.19, abs=0.005)
    later = datetime(2026, 8, 1, tzinfo=BERLIN)
    assert link.total(later.replace(hour=18), 0.10) == pytest.approx(0.369, abs=0.001)
    assert link.total(later.replace(hour=3), -0.10) == pytest.approx(0.031, abs=0.001)


@pytest.mark.parametrize(
    "samples",
    [
        pytest.param(_samples(1, lambda _: 0.15), id="one day says nothing"),
        pytest.param(_samples(4, lambda moment: 0.15 if moment.weekday() < 5 else 0.05), id="weekends differ"),
        pytest.param(_samples(4, lambda _: 0.15, factor=2.0), id="no factor of a tax"),
        pytest.param([(m, 0.1, 0.3) for m, _, _ in _samples(4, lambda _: 0)], id="the exchange price never moves"),
    ],
)
def test_prices_that_do_not_say(samples: list[tuple[datetime, float, float]]) -> None:
    """Then there is nothing to derive a forecast from."""
    assert fit_price_link(samples) is None


def test_days_of_a_kind_that_was_not_seen() -> None:
    """From working days alone nothing says what a weekend costs."""
    monday = datetime(2026, 12, 14, tzinfo=BERLIN)
    saturday = datetime(2026, 12, 19, 12, tzinfo=BERLIN)

    working_days = fit_price_link(_samples(4, lambda _: 0.15, first=monday))
    with_a_weekend = fit_price_link(_samples(4, lambda _: 0.15, first=monday + timedelta(days=3)))

    assert working_days is not None
    assert working_days.total(saturday, 0.1) is None
    assert working_days.total(saturday - timedelta(days=1), 0.1) is not None
    assert with_a_weekend is not None
    assert with_a_weekend.total(saturday, 0.1) is not None


@pytest.mark.parametrize(
    ("provider", "home", "zone"),
    [
        pytest.param("tibber", {}, "DE-LU", id="the only zone of the country"),
        pytest.param("tibber", {"details": {"price_area_code": "SE3"}, "country": "SE", "currency": "SEK"}, "SE3"),
        pytest.param("tibber", {"details": {}, "country": "SE", "currency": "SEK"}, None, id="which zone"),
        pytest.param("tibber", {"country": "NO", "currency": "NOK", "details": {}}, None, id="not covered"),
        pytest.param("tibber", {"currency": "CHF"}, None, id="other currency"),
        pytest.param("octopus_germany", {}, None, id="no exchange price"),
        pytest.param(
            "energy_charts", {"details": {"price_area_code": "DK2"}, "country": "DK", "currency": "DKK"}, "DK2"
        ),
    ],
)
def test_which_homes_have_a_forecast(provider: str, home: dict[str, Any], zone: str | None) -> None:
    """A zone the forecast covers, and a source that tells the exchange price."""
    on = {"price_forecast": {"enabled": True}}
    config = make_home_config(provider=provider, home=home, options=on)

    assert (config.forecast_zone and config.forecast_zone.code) == zone
    assert config.forecast_server == ("https://epexpredictor.batzill.com" if zone else None)


def test_the_forecast_is_off_by_default() -> None:
    """Nothing is asked unless the household turns it on."""
    assert make_home_config().forecast_server is None
