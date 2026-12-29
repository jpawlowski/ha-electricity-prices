"""The contracts of Octopus Energy Germany in the form every price source delivers."""

import asyncio
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, ClassVar, override

from custom_components.electricity_prices.api.account import (
    ElectricityPricesAccount,
    ElectricityPricesContract,
    ElectricityPricesContractState,
    ElectricityPricesHome,
)
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientTransientError,
)
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import ALL_PARTS, ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import (
    ElectricityPricesCredentialField,
    ElectricityPricesProvider,
)
from custom_components.electricity_prices.api.source_profile import (
    ElectricityPricesReservation,
    ElectricityPricesSourceProfile,
)

from .client import ElectricityPricesOctopusGermanyClient
from .grid_fees import ElectricityPricesOctopusGridFees
from .tariff import (
    QUARTER_HOUR,
    TIME_ZONE,
    ElectricityPricesOctopusAgreement,
    days_that_tell,
    price_varies,
    quarter_hours,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

# One update asks for several ranges and homes, and one answer has all of them
ANSWER_LIFETIME = timedelta(minutes=2)

type _Location = dict[str, Any]
"""A market location (`maloNumber`, `dno`, `agreements`) with its `accountNumber` and `address`."""


class ElectricityPricesOctopusGermanyProvider(ElectricityPricesProvider):
    """Prices of an Octopus tariff, all taxes and fees included, for each electricity meter point."""

    key = "octopus_germany"
    name = "Octopus Energy Germany"
    url = "https://octopusenergy.de"
    credentials = (
        ElectricityPricesCredentialField(key="email"),
        ElectricityPricesCredentialField(key="password", secret=True),
    )
    home_details = frozenset({"estimated_annual_consumption", "grid_company"})
    states_levels = False
    redact_keys: ClassVar[frozenset[str]] = frozenset({"accountNumber", "dno", "maloNumber"})
    profile = ElectricityPricesSourceProfile(
        supplier="Octopus Energy",
        countries=frozenset({"DE"}),
        # The dynamic tariff has no prices of past days
        has_past_days=False,
        reservations=frozenset({ElectricityPricesReservation.UNTESTED}),
    )

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """Return that the price is all a customer pays per kWh, with nothing said about the exchange."""
        return ElectricityPricesPriceBasis(includes=ALL_PARTS)

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self._email: str = credentials["email"]
        self._client = ElectricityPricesOctopusGermanyClient(
            self._email, credentials["password"], session=session, user_agent=user_agent, now=now
        )
        self._now = now
        self._answers: dict[str, tuple[datetime, dict[str, Any]]] = {}
        self._grid_fees = ElectricityPricesOctopusGridFees(self._client, now)
        self._lock = asyncio.Lock()

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Return the login with every market location of its accounts."""
        viewer = await self._client.async_get_viewer()
        locations: dict[str, _Location] = {}
        with _readable():
            numbers = [number for account in viewer.get("accounts") or [] if (number := account["number"])]
        answers = {number: await self._async_get_answer(number) for number in numbers}
        with _readable():
            for number, answer in answers.items():
                for location in _locations(number, answer):
                    known = locations.setdefault(location["maloNumber"], location)
                    if known is not location:
                        # The same meter under two accounts
                        locations[location["maloNumber"]] = max(known, location, key=partial(_relevance, self._now()))
            return ElectricityPricesAccount(
                id=str(viewer["id"]), name=self._email, homes=_homes(list(locations.values()), self._now())
            )

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the price of every quarter hour from start to end that Octopus knows."""
        # Within one time zone, Python compares by the clock on the wall, which repeats an hour in autumn
        if start.timestamp() >= end.timestamp():
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        account_number = home.raw.get("accountNumber")
        if not account_number:
            msg = "The home does not say which Octopus account it belongs to"
            raise ElectricityPricesApiClientTransientError(msg)

        answer = await self._async_get_answer(account_number)
        with _readable():
            nodes = [location for location in _locations(account_number, answer) if location["maloNumber"] == home.id]
            operator = next((code for node in nodes if (code := (node.get("dno") or {}).get("code"))), None)
        fees = await self._grid_fees.async_get((account_number, operator), start, end) if operator else {}
        with _readable():
            agreements = [ElectricityPricesOctopusAgreement(node) for each in nodes for node in each["agreements"]]
            prices = quarter_hours(agreements, fees, start, end)
        return [
            ElectricityPricesInterval(start=moment, end=moment + QUARTER_HOUR, total=price) for moment, price in prices
        ]

    @override
    async def async_price_varies(self, home: ElectricityPricesHome) -> bool | None:
        """Return what the tariff says, and where it has one price, what the grid fees by time of day add."""
        if home.contract is None or home.contract.varies:
            return home.contract.varies if home.contract else None
        now = self._now()
        try:
            with _readable():
                account_number = home.raw["accountNumber"]
                operator = (home.raw.get("dno") or {}).get("code")
                agreements = [ElectricityPricesOctopusAgreement(node) for node in home.raw["agreements"]]
                days = days_that_tell(agreements, now)
            if days is None:
                return None
            fees = await self._grid_fees.async_get((account_number, operator), *days) if operator else {}
            with _readable():
                return price_varies(agreements, fees, now)
        except ElectricityPricesApiClientError:
            # Unknown is a fine answer: the prices then decide
            return None

    async def _async_get_answer(self, account_number: str) -> dict[str, Any]:
        """Return an account, from the last answer while that is fresh."""
        async with self._lock:
            now = self._now()
            if (known := self._answers.get(account_number)) and now - known[0] < ANSWER_LIFETIME:
                return known[1]
            answer = await self._client.async_get_account(account_number)
            self._answers[account_number] = (now, answer)
            return answer


@contextmanager
def _readable() -> Iterator[None]:
    """Turn what goes wrong with an answer of an unknown form into the error for a failing source."""
    try:
        yield
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        msg = f"Octopus sent an answer in an unknown form: {type(error).__name__}"
        raise ElectricityPricesApiClientTransientError(msg) from error


def _locations(account_number: str, answer: Mapping[str, Any]) -> list[_Location]:
    """Return the electricity market locations of an account, each once, with the contracts of all its properties."""
    result: dict[str, _Location] = {}
    for place in answer.get("allProperties") or []:
        for node in (place or {}).get("electricityMalos") or []:
            if not node or not (number := node.get("maloNumber")):
                continue
            agreements = [agreement for agreement in node.get("agreements") or [] if agreement]
            if (known := result.get(number)) is None:
                result[number] = {
                    **node,
                    "accountNumber": account_number,
                    "address": place.get("address"),
                    "agreements": agreements,
                }
            else:
                seen = {agreement.get("id") for agreement in known["agreements"]}
                known["agreements"] += [agreement for agreement in agreements if agreement.get("id") not in seen]
    return list(result.values())


def _homes(locations: list[_Location], now: datetime) -> tuple[ElectricityPricesHome, ...]:
    """Return the market locations as homes; those at one address are told apart by the end of their number."""
    addresses = {location["maloNumber"]: _address_line(location.get("address")) for location in locations}
    shared = Counter(addresses.values())
    homes = []
    for location in locations:
        number = location["maloNumber"]
        address = addresses[number]
        homes.append(
            _home(
                location,
                address,
                now,
                name=f"{address} (…{number[-4:]})" if address and shared[address] > 1 else address,
            )
        )
    return tuple(homes)


def _home(location: _Location, address: str | None, now: datetime, *, name: str | None) -> ElectricityPricesHome:
    """Translate one market location."""
    agreements = [ElectricityPricesOctopusAgreement(node) for node in location["agreements"]]
    details = {
        "grid_company": (location.get("dno") or {}).get("name"),
        "estimated_annual_consumption": next(
            (
                consumption
                for agreement, node in zip(agreements, location["agreements"], strict=True)
                if agreement.covers(now) and (consumption := node.get("estimatedAnnualConsumption")) is not None
            ),
            None,
        ),
    }
    contract = _contract(agreements, now)
    return ElectricityPricesHome(
        id=location["maloNumber"],
        name=name,
        address=address,
        timezone=TIME_ZONE.key,
        country="DE",
        # A currency without a contract would stand for prices that need none
        currency="EUR" if contract else None,
        contract=contract,
        details={key: value for key, value in details.items() if value is not None},
        raw={
            **location,
            # Hundreds of prices, which are no property of the home
            "agreements": [
                {key: value for key, value in node.items() if key != "unitRateForecast"}
                for node in location["agreements"]
            ],
        },
    )


def _contract(agreements: list[ElectricityPricesOctopusAgreement], now: datetime) -> ElectricityPricesContract | None:
    """
    Return the agreements as one contract, from the first start to the last end; None without any.

    Changing the tariff ends an agreement and starts the next, while the customer stays one.
    """
    valid = [(agreement.start, agreement.end) for agreement in agreements if not agreement.revoked and agreement.start]
    if not valid:
        return None
    start = min(first for first, _ in valid)
    ends = [last for _, last in valid]
    return ElectricityPricesContract(
        start=start,
        end=None if None in ends else max(filter(None, ends)),
        state=ElectricityPricesContractState.RUNNING if start <= now else ElectricityPricesContractState.UNKNOWN,
        # What the tariff alone says; `async_price_varies` completes it for a home that is used
        varies=price_varies(agreements, None, now),
    )


def _relevance(now: datetime, location: _Location) -> tuple[bool, datetime]:
    """Rank a market location by whether a contract covers it now, then by the start of its last one."""
    agreements = [ElectricityPricesOctopusAgreement(node) for node in location["agreements"]]
    starts = [agreement.start for agreement in agreements if agreement.start and not agreement.revoked]
    return any(agreement.covers(now) for agreement in agreements), max(starts, default=datetime.min.replace(tzinfo=UTC))


def _address_line(address: Any) -> str | None:
    """Return an address in one line."""
    if not isinstance(address, str):
        return None
    return ", ".join(filter(None, (part.strip(" ,") for part in address.splitlines()))) or None
