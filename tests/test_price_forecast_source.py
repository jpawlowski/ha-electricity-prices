"""The forecast source, the derivation of the price to pay and which homes are offered a forecast."""

from datetime import UTC, datetime, timedelta
import json
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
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
    return ElectricityPricesEpexPredictorSource(SERVER, session=async_get_clientsession(hass), user_agent="test")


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
    ],
)
def test_an_answer_in_an_unknown_form(answer: dict[str, Any]) -> None:
    """It is an error, not a forecast of nothing."""
    with pytest.raises(ElectricityPricesApiClientTransientError):
        parse_forecast(json.dumps(answer))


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
