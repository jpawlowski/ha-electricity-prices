"""Octopus Energy Germany, against answers in the form its public schema describes."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse
from yarl import URL

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesContractState,
    ElectricityPricesHome,
    ElectricityPricesOctopusGermanyProvider,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
TOMORROW = TODAY + timedelta(days=1)
QUARTER = timedelta(minutes=15)

API = "https://api.oeg-kraken.energy/v1/graphql/"
GRID = "https://api.backend.octopusenergy.de/v1/graphql/"
CREDENTIALS = {"email": "user@example.com", "password": "secret"}  # betterleaks:allow


def rate(net: float, gross: float, *windows: tuple[str, str], name: str = "STANDARD") -> dict[str, Any]:
    """Return a unit rate, with 19 % VAT."""
    return {
        "timeslotName": name,
        "timeslotActivationRules": [{"activeFromTime": first, "activeToTime": last} for first, last in windows],
        "netUnitRateCentsPerKwh": str(net),
        "latestGrossUnitRateCentsPerKwh": str(gross),
        "grossRateInformation": [
            {"date": "2021-01-01", "rateValidToDate": None, "grossRate": str(gross), "vatRate": "19"}
        ],
    }


def fixed(net: float, gross: float) -> dict[str, Any]:
    """Return the unit rate of a fixed tariff."""
    return {"__typename": "SimpleProductUnitRateInformation", **rate(net, gross)}


GO = {
    "__typename": "TimeOfUseProductUnitRateInformation",
    "rates": [
        rate(12, 14.28, ("00:00:00", "05:00:00"), name="GO"),
        rate(25, 29.75, ("05:00:00", "00:00:00")),
    ],
}


def agreement(price: dict[str, Any], start: str = "2026-01-01T00:00:00+01:00", **other: Any) -> dict[str, Any]:
    """Return a contract."""
    return {
        "id": other.pop("id", 1),
        "validFrom": start,
        "validTo": None,
        "isRevoked": False,
        "estimatedAnnualConsumption": 3500,
        "product": {"code": "DEU-ELECTRICITY-X", "fullName": "X", "isTimeOfUse": False},
        "unitRateInformation": price,
        "unitRateForecast": None,
        **other,
    }


def dynamic(prices: list[float] | None, start: datetime = TODAY) -> dict[str, Any]:
    """Return a dynamic contract that lists prices from a moment on."""
    return agreement(
        {"__typename": "TimeOfUseProductUnitRateInformation", "rates": [rate(20, 23.8)]},
        product={"code": "DEU-ELECTRICITY-DYNAMIC-OCTOPUS-12", "fullName": "Dynamic", "isTimeOfUse": True},
        unitRateForecast=None
        if prices is None
        else [
            {
                "validFrom": (start + QUARTER * index).astimezone(UTC).isoformat(),
                "validTo": (start + QUARTER * (index + 1)).astimezone(UTC).isoformat(),
                "unitRateInformation": {
                    "__typename": "TimeOfUseProductUnitRateInformation",
                    "rates": [{"latestGrossUnitRateCentsPerKwh": str(price)}],
                },
            }
            for index, price in enumerate(prices)
        ],
    )


def malo(*agreements: dict[str, Any], number: str = "10000000001", operator: str = "9900001") -> dict[str, Any]:
    """Return a market location."""
    return {"maloNumber": number, "dno": {"code": operator, "name": "Netz GmbH"}, "agreements": list(agreements)}


def place(*malos: dict[str, Any], address: str | None = "Teststraße 1\n10115 Berlin") -> dict[str, Any]:
    """Return a property."""
    return {"id": "1", "address": address, "electricityMalos": list(malos)}


def grid_fee(kind: str, first: str, last: str, cents: float, **other: Any) -> dict[str, Any]:
    """Return a grid fee by time of day, valid in 2026."""
    return {
        "gridFeeKwhRateType": kind,
        "rateTypeIntervalStart": first,
        "rateTypeIntervalEnd": last,
        "validFrom": "2026-01-01T00:00:00+01:00",
        "validTo": "2027-01-01T00:00:00+01:00",
        "gridFeeInCentsPerKwh": str(cents),
        **other,
    }


MODULE_3 = [
    grid_fee("STANDARD", "00:00:00", "00:00:00", 9),
    grid_fee("OFFPEAK", "00:00:00", "06:00:00", 3),
    grid_fee("PEAK", "17:00:00", "20:00:00", 14),
]


def failure(code: str, path: list[Any] | None = None) -> dict[str, Any]:
    """Return a GraphQL error."""
    return {"message": "Something about user@example.com", "path": path, "extensions": {"errorCode": code}}


class OctopusServer:
    """Answers the queries, and counts them."""

    def __init__(self, aioclient_mock: AiohttpClientMocker) -> None:
        """Start with one home that has a fixed price."""
        self.now = TODAY + timedelta(hours=14)
        self.accounts: dict[str, list[dict[str, Any]]] = {"A-1": [place(malo(agreement(fixed(25, 29.75))))]}
        self.grid_fees: list[dict[str, Any]] = []
        self.module = "MODULE_3"
        self.grid_fees_of: Callable[[str, str], list[dict[str, Any]]] = lambda _operator, _day: self.grid_fees
        self.login_errors: list[dict[str, Any]] = []
        self.account_errors: list[dict[str, Any]] = []
        self.grid: Callable[[], dict[str, Any]] | None = None
        self.calls: list[str] = []
        self.valid_token = 0
        aioclient_mock.post(API, side_effect=self._answer)
        aioclient_mock.post(GRID, side_effect=self._answer)

    async def _answer(self, method: str, url: URL, data: dict[str, Any]) -> AiohttpClientMockResponse:
        return AiohttpClientMockResponse(method, url, json=self._body(data["query"].split()[1], data["variables"]))

    def _grid_fee_answer(self, variables: dict[str, Any]) -> dict[str, Any]:
        fees = self.grid_fees_of(variables["gridOperatorCode"], variables["date"])
        return {"module": self.module if fees else None, "gridFees": fees}

    def _body(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        name = query.partition("(")[0]
        self.calls.append(name)
        if name == "Login":
            assert variables == CREDENTIALS
            if self.login_errors:
                return {"data": {"obtainKrakenToken": None}, "errors": self.login_errors}
            self.valid_token += 1
            expiry = int((self.now + timedelta(hours=1)).timestamp())
            return {"data": {"obtainKrakenToken": {"token": f"token-{self.valid_token}", "payload": {"exp": expiry}}}}
        if name == "Viewer":
            return {"data": {"viewer": {"id": "4711", "accounts": [{"number": number} for number in self.accounts]}}}
        if name == "GridFees":
            return self.grid() if self.grid else {"data": {"variableGridFees": self._grid_fee_answer(variables)}}
        properties = self.accounts[variables["accountNumber"]]
        return {"data": {"account": {"allProperties": properties}}, "errors": self.account_errors}


@pytest.fixture
async def server(aioclient_mock: AiohttpClientMocker) -> OctopusServer:
    """The API of Octopus."""
    return OctopusServer(aioclient_mock)


@pytest.fixture
async def provider(hass: HomeAssistant, server: OctopusServer) -> ElectricityPricesOctopusGermanyProvider:
    """The source with a login."""
    return ElectricityPricesOctopusGermanyProvider(
        CREDENTIALS, session=async_get_clientsession(hass), user_agent="Test/1.0", now=lambda: server.now
    )


async def _home(provider: ElectricityPricesOctopusGermanyProvider) -> ElectricityPricesHome:
    [home] = (await provider.async_get_account()).homes
    return home


async def _prices(
    provider: ElectricityPricesOctopusGermanyProvider, start: datetime = TODAY, end: datetime = TOMORROW
) -> dict[str, float]:
    """Return the price of each quarter hour by its local time."""
    prices = await provider.async_get_prices(await _home(provider), start, end)
    assert all(price.end - price.start == QUARTER for price in prices)
    return {price.start.astimezone(BERLIN).strftime("%d %H:%M"): price.total for price in prices}


@pytest.mark.unit
async def test_a_market_location_is_a_home(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The login is the account, whatever customer numbers it has; the forecast is no property of a home."""
    server.accounts = {
        "A-1": [place(malo(dynamic([1.0]))), place(malo(agreement(GO), number="10000000002"))],
        "A-2": [place(address="Nur Gas 2"), place(malo(number="10000000003"), address="Leer 3")],
    }

    account = await provider.async_get_account()

    assert (account.id, account.name) == ("4711", "user@example.com")
    assert [(home.id, home.name) for home in account.homes] == [
        ("10000000001", "Teststraße 1, 10115 Berlin (…0001)"),
        ("10000000002", "Teststraße 1, 10115 Berlin (…0002)"),
        ("10000000003", "Leer 3"),
    ]
    first, _, last = account.homes
    assert (first.timezone, first.country, first.currency) == ("Europe/Berlin", "DE", "EUR")
    assert first.details == {"grid_company": "Netz GmbH", "estimated_annual_consumption": 3500}
    assert first.contract is not None
    assert (first.contract.state, first.contract.end) == (ElectricityPricesContractState.RUNNING, None)
    assert "unitRateForecast" not in first.raw["agreements"][0]
    assert last.contract is None
    assert last.currency is None, "the setup would offer a home without prices"


@pytest.mark.unit
@pytest.mark.parametrize(
    "other",
    [
        pytest.param({"start": "2027-02-01T00:00:00+01:00"}, id="starts-later"),
        pytest.param({"start": "2026-06-01T00:00:00+02:00", "isRevoked": True}, id="revoked"),
    ],
)
@pytest.mark.parametrize("numbers", [("A-1", "A-2"), ("A-2", "A-1")])
async def test_the_account_that_supplies_a_meter_now_wins(
    provider: ElectricityPricesOctopusGermanyProvider,
    server: OctopusServer,
    other: dict[str, Any],
    numbers: tuple[str, str],
) -> None:
    """Whatever order Octopus lists the accounts in."""
    places = {
        "A-1": [place(malo(agreement(fixed(25, 29.75))))],
        "A-2": [place(malo(agreement(fixed(20, 23.8), **other)))],
    }
    server.accounts = {number: places[number] for number in numbers}

    assert set((await _prices(provider)).values()) == {0.2975}


@pytest.mark.unit
async def test_changing_the_tariff_does_not_end_the_contract(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Each quarter hour has the price of the agreement it lies in; a revoked one never applied."""
    midnight = "2026-12-30T00:00:00+01:00"
    server.accounts["A-1"] = [
        place(
            malo(
                agreement(fixed(25, 29.75), start="2025-06-01T00:00:00+02:00", validTo=midnight),
                agreement(fixed(20, 23.8), start=midnight, id=2),
                agreement(fixed(1, 1.19), start="2026-12-01T00:00:00+01:00", id=3, isRevoked=True),
            )
        )
    ]

    home = await _home(provider)
    prices = await _prices(provider, TOMORROW - QUARTER, TOMORROW + QUARTER)

    assert home.contract is not None
    assert home.contract.start == datetime(2025, 6, 1, tzinfo=BERLIN)
    assert home.contract.end is None
    assert prices == {"29 23:45": 0.2975, "30 00:00": 0.238}


@pytest.mark.unit
async def test_a_contract_that_has_not_started_has_no_prices(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The home then waits for the start."""
    server.accounts["A-1"] = [place(malo(agreement(GO, start="2027-02-01T00:00:00+01:00")))]

    home = await _home(provider)

    assert home.contract is not None
    assert home.contract.state is ElectricityPricesContractState.UNKNOWN
    assert await _prices(provider) == {}


@pytest.mark.unit
async def test_a_price_by_time_of_day_is_rolled_out(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """A window can end at midnight, and the past is as good as today."""
    server.accounts["A-1"] = [place(malo(agreement(GO)))]

    prices = await _prices(provider, TODAY - timedelta(days=28), TOMORROW)

    assert len(prices) == 29 * 96
    assert [prices[key] for key in ("29 00:00", "29 04:45", "29 05:00", "29 23:45")] == [0.1428, 0.1428, 0.2975, 0.2975]


@pytest.mark.unit
async def test_windows_follow_the_clock_on_the_day_it_changes(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """On 25 October 2026 the cheap window from midnight to five lasts six hours."""
    server.accounts["A-1"] = [place(malo(agreement(GO)))]
    day = datetime(2026, 10, 25, tzinfo=BERLIN)

    prices = await provider.async_get_prices(await _home(provider), day, day + timedelta(days=1))

    assert len(prices) == 100
    assert sum(price.total == 0.1428 for price in prices) == 24


@pytest.mark.unit
async def test_the_vat_of_the_day_counts(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The gross price can change with the VAT inside a contract."""
    price = fixed(20, 24)
    price["grossRateInformation"] = [
        {"date": "2026-01-01", "rateValidToDate": "2026-12-30", "grossRate": "23.8", "vatRate": "19"},
        {"date": "2026-12-30", "rateValidToDate": None, "grossRate": "24", "vatRate": "20"},
    ]
    server.accounts["A-1"] = [place(malo(agreement(price)))]

    assert await _prices(provider, TOMORROW - QUARTER, TOMORROW + QUARTER) == {"29 23:45": 0.238, "30 00:00": 0.24}


@pytest.mark.unit
async def test_a_dynamic_tariff_has_the_listed_prices_only(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Yesterday is gone and tomorrow may not be there yet. The base rate of the contract is no price of its own."""
    server.accounts["A-1"] = [place(malo(dynamic([10.5, -2.0])))]
    assert await _prices(provider, TODAY - timedelta(days=1), TOMORROW) == {"29 00:00": 0.105, "29 00:15": -0.02}

    server.now += timedelta(minutes=5)
    server.accounts["A-1"] = [place(malo(dynamic(None)))]
    assert await _prices(provider) == {}


@pytest.mark.unit
async def test_a_failed_forecast_is_an_outage(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The prices in the pool stay in use until Octopus can deliver again; the account itself is fine."""
    server.accounts["A-1"] = [place(malo(dynamic(None)))]
    path = ["account", "allProperties", 0, "electricityMalos", 0, "agreements", 0, "unitRateForecast"]
    server.account_errors = [failure("KT-CT-3956", path)]
    home = await _home(provider)

    with pytest.raises(ElectricityPricesApiClientTransientError, match="dynamic tariff"):
        await provider.async_get_prices(home, TODAY, TOMORROW)


@pytest.mark.unit
async def test_grid_fees_by_time_of_day_change_the_price(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The tariff contains the standard fee of 9 ct; the difference counts with VAT, and only while it is valid."""
    server.grid_fees = MODULE_3

    prices = await _prices(provider, TODAY, TOMORROW)

    assert prices["29 05:45"] == pytest.approx(0.2975 - 0.06 * 1.19)
    assert prices["29 06:00"] == 0.2975
    assert prices["29 17:00"] == pytest.approx(0.2975 + 0.05 * 1.19)
    assert prices["29 20:00"] == 0.2975

    new_year = datetime(2027, 1, 1, tzinfo=BERLIN)
    assert (await _prices(provider, new_year, new_year + QUARTER)) == {"01 00:00": 0.2975}


@pytest.mark.unit
async def test_without_one_standard_fee_there_is_nothing_to_compare_with(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The price of the tariff then stays as it is."""
    server.grid_fees = MODULE_3[1:]
    assert set((await _prices(provider)).values()) == {0.2975}


@pytest.mark.unit
async def test_grid_fees_need_module_3(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Octopus can send the windows of the grid operator to customers with a flat fee as well."""
    server.grid_fees, server.module = MODULE_3, "MODULE_1"
    assert set((await _prices(provider)).values()) == {0.2975}


@pytest.mark.unit
async def test_every_day_has_the_grid_fees_that_were_reported_for_it(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Fees without an end are replaced one day, and end when the customer leaves the module."""
    old = [{**fee, "validTo": None} for fee in MODULE_3]
    new = [{**fee, "validFrom": "2026-12-10T00:00:00+01:00"} for fee in old]
    new[1] = {**new[1], "gridFeeInCentsPerKwh": "5"}
    server.grid_fees_of = lambda _, day: old if day < "2026-12-10" else new if day < "2026-12-20" else []

    prices = await _prices(provider, TODAY - timedelta(days=28), TOMORROW)

    assert {day: prices[f"{day:02} 02:00"] for day in (1, 9, 10, 19, 20, 29)} == {
        1: pytest.approx(0.2261),
        9: pytest.approx(0.2261),
        10: pytest.approx(0.2499),
        19: pytest.approx(0.2499),
        20: 0.2975,
        29: 0.2975,
    }
    assert server.calls.count("GridFees") < 15, "the changes are narrowed down, not asked for day by day"


@pytest.mark.unit
async def test_fees_that_applied_for_a_month_are_found(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """The first and the last day of the range know nothing of them."""
    server.grid_fees_of = lambda _, day: MODULE_3 if day.startswith("2026-11") else []
    start = datetime(2026, 10, 20, tzinfo=BERLIN)

    prices = await provider.async_get_prices(await _home(provider), start, datetime(2026, 12, 10, tzinfo=BERLIN))

    cheap = {price.start.astimezone(BERLIN).date().isoformat() for price in prices if price.total < 0.29}
    assert (min(cheap), max(cheap), len(cheap)) == ("2026-11-01", "2026-11-30", 30)


@pytest.mark.unit
async def test_homes_have_the_fees_of_their_own_grid_operator(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """One account can have homes in two grids."""
    price = agreement(fixed(25, 29.75))
    server.accounts["A-1"] = [
        place(malo(price)),
        place(malo(price, number="10000000002", operator="9900002"), address="Anderswo 2"),
    ]
    server.grid_fees_of = lambda operator, _: MODULE_3 if operator == "9900001" else []
    first, second = (await provider.async_get_account()).homes

    totals = [
        {price.total for price in await provider.async_get_prices(home, TODAY, TOMORROW)} for home in (first, second)
    ]

    assert [len(total) for total in totals] == [3, 1]


@pytest.mark.unit
async def test_the_last_grid_fees_stand_in(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Without any, a price that may lack a part must not reach the pool. A refusal is no outage and is not kept."""
    server.grid = lambda: {"data": None, "errors": [failure("KT-CT-1199")]}
    with pytest.raises(ElectricityPricesApiClientTransientError):
        await _prices(provider)

    server.grid = lambda: {"data": {"variableGridFees": None}, "errors": [failure("OE-0101")]}
    assert (await _prices(provider))["29 00:00"] == 0.2975

    server.now += timedelta(hours=1, minutes=1)
    server.grid, server.grid_fees = None, MODULE_3
    with_fees = await _prices(provider)
    assert with_fees["29 00:00"] == pytest.approx(0.2261)

    server.grid = lambda: {"data": None, "errors": [failure("KT-CT-1199")]}
    assert (await _prices(provider, TOMORROW, TOMORROW + QUARTER))["30 00:00"] == pytest.approx(0.2261)
    new_year = datetime(2027, 1, 1, tzinfo=BERLIN)
    with pytest.raises(ElectricityPricesApiClientTransientError):
        await _prices(provider, new_year, new_year + QUARTER)


@pytest.mark.unit
async def test_known_grid_fees_win_over_a_refusal(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Also while the server is left alone. Beyond their end, the home waits for an answer."""
    server.grid_fees = MODULE_3
    await _prices(provider)
    server.grid = lambda: {"data": {"variableGridFees": None}, "errors": [failure("OE-9999")]}

    for day in (TOMORROW, TOMORROW + timedelta(days=1)):
        assert list((await _prices(provider, day, day + QUARTER)).values()) == [pytest.approx(0.2261)]
    new_year = datetime(2027, 1, 1, tzinfo=BERLIN)
    with pytest.raises(ElectricityPricesApiClientTransientError, match="2027-01-01"):
        await _prices(provider, new_year, new_year + QUARTER)


@pytest.mark.unit
async def test_one_login_and_one_answer_serve_an_update(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Several ranges cost one request; a token is used until shortly before its end."""
    home = await _home(provider)
    for day in range(3):
        await provider.async_get_prices(home, TODAY + timedelta(days=day), TOMORROW + timedelta(days=day))
    assert server.calls.count("Login") == 1
    assert server.calls.count("Account") == 1

    server.now += timedelta(minutes=54)
    await provider.async_get_prices(home, TODAY, TOMORROW)
    assert server.calls.count("Login") == 1
    assert server.calls.count("Account") == 2

    server.now += timedelta(minutes=3)
    await provider.async_get_prices(home, TODAY, TOMORROW)
    assert server.calls.count("Login") == 2


@pytest.mark.unit
async def test_a_refused_token_is_replaced_once(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Octopus can end a token early; if it refuses the next one too, the update fails."""
    body, refusals = server._body, [2]  # noqa: SLF001 - The server of this test module.

    def refuse(query: str, variables: dict[str, Any]) -> dict[str, Any]:
        if query.startswith("Viewer") and refusals[0]:
            refusals[0] -= 1
            server.calls.append("Refused")
            return {"data": {"viewer": None}, "errors": [failure("KT-CT-1124")]}
        return body(query, variables)

    monkeypatch.setattr(server, "_body", refuse)
    with pytest.raises(ElectricityPricesApiClientTransientError, match="new token"):
        await provider.async_get_account()
    assert server.calls == ["Login", "Refused", "Login", "Refused"]

    refusals[0] = 1
    assert (await provider.async_get_account()).id == "4711"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("code", "error", "message"),
    [
        ("KT-CT-1134", ElectricityPricesApiClientAuthenticationError, "Octopus refused the login (KT-CT-1134)"),
        ("KT-CT-1136", ElectricityPricesApiClientTransientError, "Octopus refused the login (KT-CT-1136)"),
        ("KT-CT-1199", ElectricityPricesApiClientRateLimitError, None),
    ],
)
async def test_only_wrong_credentials_ask_for_new_ones(
    provider: ElectricityPricesOctopusGermanyProvider,
    server: OctopusServer,
    code: str,
    error: type[Exception],
    message: str | None,
) -> None:
    """Octopus has refused correct logins for days, also across a restart. The message repeats no text of Octopus."""
    server.login_errors = [failure(code)]

    with pytest.raises(error) as caught:
        await provider.async_get_account()

    assert type(caught.value) is error
    assert message is None or str(caught.value) == message


@pytest.mark.unit
async def test_a_home_without_an_address_is_named_by_nobody(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer
) -> None:
    """Its number stands in then."""
    server.accounts["A-1"] = [place(malo(), malo(number="10000000002"), address=None)]
    assert [home.name for home in (await provider.async_get_account()).homes] == [None, None]


@pytest.mark.unit
@pytest.mark.parametrize(
    "properties",
    [
        pytest.param([place(malo(agreement(fixed(1, 1.19), start="soon")))], id="no-date"),
        pytest.param([place(malo(agreement({"rates": [{"timeslotActivationRules": [{}]}]})))], id="no-window"),
        pytest.param(["?"], id="no-property"),
        pytest.param(None, id="nothing"),
    ],
)
async def test_an_answer_of_another_form_is_an_outage(
    provider: ElectricityPricesOctopusGermanyProvider, server: OctopusServer, properties: Any
) -> None:
    """Octopus may change its API; the prices in the pool stay in use then."""
    home = await _home(provider)
    server.now += timedelta(minutes=5)
    server.accounts["A-1"] = properties

    with pytest.raises(ElectricityPricesApiClientTransientError):
        await provider.async_get_prices(home, TODAY, TOMORROW)


@pytest.mark.unit
@pytest.mark.parametrize(
    "failing",
    [{"exc": TimeoutError()}, {"status": 503}, {"text": "<html>"}, {"status": 429, "headers": {"Retry-After": "60"}}],
    ids=["timeout", "server-error", "no-json", "rate-limit"],
)
async def test_a_server_without_an_answer_is_an_outage(
    provider: ElectricityPricesOctopusGermanyProvider, aioclient_mock: AiohttpClientMocker, failing: dict[str, Any]
) -> None:
    """And no reason to ask for the credentials."""
    aioclient_mock.clear_requests()
    aioclient_mock.post(API, **failing)

    with pytest.raises(ElectricityPricesApiClientTransientError):
        await provider.async_get_account()
