"""
The price source "Exchange prices": the services of the exchange price that the user chose, in their order.

For every request the first service that has the zone and is not paused is asked. The next one is asked for the days
that it failed for, that have gaps up to today, or that lack tomorrow although the auction must have been published, so
that a service that only stands in is not asked while the first one has everything. A whole day comes from one service:
they convert into other currencies differently. A service that fails is not tried again within the same request.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import count
import logging
from typing import TYPE_CHECKING, Any, ClassVar, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.api.entsoe import ElectricityPricesEntsoeService
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    with_delivered,
)
from custom_components.electricity_prices.api.exchange_service import others_wait
from custom_components.electricity_prices.api.nord_pool import ElectricityPricesNordPoolService
from custom_components.electricity_prices.api.price_basis import ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import ElectricityPricesProvider
from custom_components.electricity_prices.api.smard import ElectricityPricesSmardService
from custom_components.electricity_prices.api.zones import ZONES

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone
    from custom_components.electricity_prices.api.exchange_service import ElectricityPricesExchangeService
    from custom_components.electricity_prices.api.interval import ElectricityPricesInterval

_LOGGER = logging.getLogger(__name__)

CONF_SERVICES = "services"

SERVICES: dict[str, type[ElectricityPricesExchangeService]] = {
    service.key: service
    for service in (
        ElectricityPricesSmardService,
        ElectricityPricesEntsoeService,
        ElectricityPricesNordPoolService,
    )
}
"""Every service of exchange prices by its key, in the order the setup offers them. A new one is added here."""

# A delivery day of the auction, the same for every zone
MARKET_TIMEZONE = ZoneInfo("Europe/Brussels")
# The auction is at noon and publishes about an hour later; from here on a missing tomorrow is a fault of a service
PUBLISHED_BY = time(14)

# How long a service is left alone after it failed, so that standing in does not add a request to every update. A
# refusal or rejected token lasts longer than an outage.
PAUSE_AFTER_FAILURE = timedelta(minutes=10)
PAUSE_AFTER_REFUSAL = timedelta(hours=1)
# How long a service that only stands in is not asked again for a day up to today that it had nothing to add to
ASK_STAND_IN_AGAIN_AFTER = timedelta(hours=1)
# Days with less between them are asked for in one request, which the files and ranges of the services cover
NEAR = timedelta(days=7)
NOTES_KEPT = 200

type _Prices = list[ElectricityPricesInterval]


class ElectricityPricesExchangeProvider(ElectricityPricesProvider):
    """Day-ahead exchange prices, net and without any fee, from the services the user chose."""

    key = "exchange"
    name = "Exchange prices"
    url = "https://jpawlowski.github.io/ha-electricity-prices/user/exchange-prices"
    offers_zones = True
    market_timezone = MARKET_TIMEZONE.key
    states_levels = False
    home_details = frozenset({"price_area_code"})
    redact_keys = frozenset({"security_token"})
    services: ClassVar[Mapping[str, type[ElectricityPricesExchangeService]]] = SERVICES

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """Return that the price is the bare one of the exchange."""
        return ElectricityPricesPriceBasis(has_exchange_price=True)

    @override
    @classmethod
    def config_from(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return the chosen services and what they need of the data of a config entry."""
        services = cls.chosen(data)
        fields = {field.key for key in services for field in cls.services[key].credentials}
        return {CONF_SERVICES: services} | {key: data[key] for key in fields if data.get(key)}

    @override
    @classmethod
    def lacks_credentials(cls, data: Mapping[str, Any]) -> bool:
        """Return whether no service is chosen or one lacks what it needs."""
        services = cls.chosen(data)
        return not services or any(
            not data.get(field.key) for key in services for field in cls.services[key].credentials
        )

    @override
    @classmethod
    def credit(cls, data: Mapping[str, Any]) -> str:
        """Return who the attribution names: the services in use."""
        return "; ".join(cls.services[key].data_credit or cls.services[key].name for key in cls.chosen(data))

    @override
    @classmethod
    def extra_credits(cls, delivered_by: frozenset[str]) -> list[str]:
        """Return who else to name for prices a service took from its reserve."""
        return [
            credit
            for service in cls.services.values()
            for key, (_, credit) in service.reserves.items()
            if key in delivered_by
        ]

    @classmethod
    def delivery_name(cls, delivered_by: str) -> str | None:
        """Return the name of the service or reserve that delivered prices."""
        if service := cls.services.get(delivered_by):
            return service.name
        return next(
            (name for each in cls.services.values() for key, (name, _) in each.reserves.items() if key == delivered_by),
            None,
        )

    @classmethod
    def chosen(cls, data: Mapping[str, Any]) -> list[str]:
        """Return the keys of the chosen services that exist, in their order."""
        # "energy_charts" is what the service SMARD was called before any release
        keys = ("smard" if key == "energy_charts" else key for key in data.get(CONF_SERVICES) or ())
        return [key for key in keys if key in cls.services]

    @classmethod
    def zones_of(cls, services: list[str]) -> tuple[str, ...]:
        """Return every zone that at least one of the services has."""
        return tuple(code for code in ZONES if any(code in cls.services[key].zones for key in services))

    @classmethod
    def services_for(cls, zones: list[str]) -> list[str]:
        """Return the services that have at least one of the zones; all of them for no zone."""
        return [key for key, service in cls.services.items() if not zones or service.zones & set(zones)]

    @classmethod
    def preselect(cls, zones: list[str]) -> list[str]:
        """
        Return the services a new setup starts with for these zones, the one to ask first first.

        The best is one without an account whose terms allow the use, else one that needs an account, and only where
        nothing else has a zone one whose terms forbid it. Each further one is there for a zone the others lack.
        """

        def rank(key: str) -> tuple[bool, bool]:
            service = cls.services[key]
            return service.terms_forbid_use, bool(service.credentials)

        ranked = sorted(cls.services_for(zones), key=rank)
        if not zones:
            return ranked[:1]
        chosen: list[str] = []
        missing = set(zones)
        for key in ranked:
            if missing & cls.services[key].zones:
                chosen.append(key)
                missing -= cls.services[key].zones
        return chosen

    @classmethod
    def lacking(cls, services: list[str], zone: str) -> list[str]:
        """Return the names of the services that do not have a zone."""
        return [cls.services[key].name for key in services if zone not in cls.services[key].zones]

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self._now = now
        self._services = {
            key: self.services[key](credentials, session=session, user_agent=user_agent, now=now)
            for key in self.chosen(credentials)
        }
        # Each pause with its number, so that an answer to an older request does not end it
        self._paused: dict[str, tuple[datetime, ElectricityPricesApiClientError, int]] = {}
        self._numbers = count()
        # Until when a stand-in is not asked for a day again, and for how many seconds of it it had prices
        self._lacked: dict[tuple[str, str, date], tuple[datetime, float]] = {}
        self._reported: set[tuple[str, date]] = set()

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Return the zones of the chosen services, which are known without asking anybody."""
        zones = self.zones_of(list(self._services))
        return ElectricityPricesAccount(id="public", name="", homes=tuple(ZONES[code].as_home() for code in zones))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices of every delivery day the range touches, each from one service."""
        # Two times of one zone are compared by the clock on the wall, which repeats an hour in autumn
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        candidates = [key for key in self._services if home.id in self._services[key].zones]
        if not candidates:
            msg = f"No chosen service has the bidding zone {home.id}"
            raise ElectricityPricesApiClientError(msg)

        first = start.astimezone(MARKET_TIMEZONE).date()
        last = (end - timedelta(microseconds=1)).astimezone(MARKET_TIMEZONE).date()
        days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
        request = _Request(ZONES[home.id], days, candidates, self._now())
        for key in candidates:
            if not request.pending:
                break
            await self._async_ask(key, request)
        return self._answer(request)

    async def _async_ask(self, key: str, request: _Request) -> None:
        """Ask one service for the days that are still open."""
        now = request.now
        paused = self._paused.get(key)
        if paused and now < paused[0]:
            request.failed(key, sorted(request.pending), _remaining(paused[1], paused[0] - now))
            return
        stands_in = key != request.candidates[0]
        days = [
            day for day in sorted(request.pending) if not (stands_in and self._has_nothing_to_add(key, day, request))
        ]
        if len(days) < len(request.pending):
            # It did answer these days, a short while ago
            request.answers += 1
        service = self._services[key]
        spans = _spans(days, timedelta(days=1) if service.asks_by_day else NEAR)

        waiting = others_wait.set(key != request.candidates[-1])
        try:
            for index, span in enumerate(spans):
                number = next(self._numbers)
                try:
                    intervals = await service.async_get_prices(
                        request.zone, _midnight(span[0]), _midnight(span[-1] + timedelta(days=1))
                    )
                except ElectricityPricesApiClientError as error:
                    self._pause(key, error, request)
                    request.failed(key, [day for rest in spans[index:] for day in rest], error)
                    return
                if (paused := self._paused.get(key)) is None or paused[2] < number:
                    self._paused.pop(key, None)
                    self._report_token(key, rejected=False)
                answered = request.answered(key, span, intervals)
                if not stands_in:
                    continue
                for day, (covered, added) in answered.items():
                    # Zeros are only believed once everybody has been asked about them, every time
                    if not added and day <= request.today and day in request.pending and day not in request.zeros:
                        self._lacked[key, request.zone.code, day] = (now + ASK_STAND_IN_AGAIN_AFTER, covered)
                        _trim(self._lacked)
        finally:
            others_wait.reset(waiting)

    def _has_nothing_to_add(self, key: str, day: date, request: _Request) -> bool:
        """
        Return whether a stand-in answered a day a short while ago and had nothing beyond what is there now.

        It is asked anyway while zeros wait for its word.
        """
        note = self._lacked.get((key, request.zone.code, day))
        if note is None or request.now >= note[0] or day in request.zeros:
            return False
        best = request.best.get(day)
        return note[1] <= (_duration(best[1]) if best else 0)

    def _pause(self, key: str, error: ElectricityPricesApiClientError, request: _Request) -> None:
        """Leave a service alone after it failed, where that spares a request."""
        if isinstance(error, ElectricityPricesApiClientRateLimitError):
            pause = timedelta(seconds=error.retry_after) if error.retry_after else PAUSE_AFTER_REFUSAL
        elif isinstance(error, ElectricityPricesApiClientAuthenticationError):
            pause = PAUSE_AFTER_REFUSAL
        elif len(request.candidates) > 1:
            pause = (
                PAUSE_AFTER_REFUSAL
                if isinstance(error, ElectricityPricesApiClientPermissionError)
                else PAUSE_AFTER_FAILURE
            )
        else:
            return
        self._paused[key] = (request.now + pause, error, next(self._numbers))
        _LOGGER.info("%s failed, leaving it alone for %s: %s", self.services[key].name, pause, error)

    def _answer(self, request: _Request) -> list[ElectricityPricesInterval]:
        """Return what the services delivered, or raise the most helpful of their errors."""
        for day, (key, prices) in request.zeros.items():
            # Zeros for a whole day are believed once no service says otherwise and none failed. Where the day need
            # not be there yet, having nothing says nothing, so then every service has to say the same.
            if (
                day not in request.best
                and day not in request.unanswered
                and (request.is_due(day) or request.zero_services[day] == set(request.candidates))
            ):
                request.best[day] = (key, prices)

        self._report_incomplete(request)
        result: _Prices = [
            # A service with a reserve says which of the two it was
            replace(interval, delivered_by=interval.delivered_by or key)
            for day in request.days
            if day in request.best
            for key, prices in (request.best[day],)
            for interval in prices
        ]
        error = self._error_of(request, delivered=bool(result))
        # Rejected credentials that start no reauthentication are only fixed if the user hears of them
        if not isinstance(error, ElectricityPricesApiClientAuthenticationError):
            for key, rejection in request.errors.items():
                if _is_rejection(rejection):
                    self._report_token(key, rejected=True)
        if error:
            raise with_delivered(error, result if request.answers else None)
        return result

    def _error_of(self, request: _Request, *, delivered: bool) -> ElectricityPricesApiClientError | None:
        """
        Return the error to raise, or None if what was delivered will do.

        It will not where a service failed and either nothing was delivered that should be, or a day up to today has no
        price from anybody. What was delivered goes with the error.
        """
        if not request.errors:
            return None
        if not delivered and (not request.answers or request.days[0] <= request.today):
            return _most_helpful(request)
        if any(day <= request.today and day in request.unanswered and day not in request.best for day in request.days):
            return _most_helpful(request)
        return None

    def _report_incomplete(self, request: _Request) -> None:
        """Say once which days no service has all prices of."""
        for day, (_, prices) in request.best.items():
            if (
                len(request.candidates) > 1
                and day <= request.today
                and _duration(prices) < _length(day)
                and (request.zone.code, day) not in self._reported
            ):
                self._reported.add((request.zone.code, day))
                _LOGGER.info("No service has all prices of %s on %s, using the most complete", request.zone.code, day)

    def _report_token(self, key: str, *, rejected: bool) -> None:
        """Tell the listener whether a service that needs credentials takes them."""
        service = self.services[key]
        if service.credentials and self.rejected_listener is not None:
            self.rejected_listener(service.name, rejected)


class _Request:
    """One request for days of a zone, and what the services have said about them so far."""

    def __init__(self, zone: ElectricityPricesZone, days: list[date], candidates: list[str], now: datetime) -> None:
        """Start with every day open."""
        self.zone = zone
        self.days = days
        self.candidates = candidates
        self.now = now
        self.today = now.astimezone(MARKET_TIMEZONE).date()
        self.published = now.astimezone(MARKET_TIMEZONE).time() >= PUBLISHED_BY
        self.pending = set(days)
        self.best: dict[date, tuple[str, _Prices]] = {}
        self.zeros: dict[date, tuple[str, _Prices]] = {}
        self.zero_services: dict[date, set[str]] = {}
        self.unanswered: set[date] = set()
        self.errors: dict[str, ElectricityPricesApiClientError] = {}
        self.answers = 0

    def is_due(self, day: date) -> bool:
        """Return whether the prices of a day must be published by now."""
        return day <= self.today or (day == self.today + timedelta(days=1) and self.published)

    def failed(self, key: str, days: list[date], error: ElectricityPricesApiClientError) -> None:
        """Note that a service said nothing about days, which stay open."""
        self.errors[key] = error
        self.unanswered.update(days)

    def answered(
        self, key: str, days: list[date], intervals: list[ElectricityPricesInterval]
    ) -> dict[date, tuple[float, bool]]:
        """
        Keep the most complete prices of each day, and close the days nobody else has to be asked for.

        Returns:
            For each day, for how many seconds the service has prices, and whether it added to what was there.

        """
        self.answers += 1
        by_day: dict[date, _Prices] = {day: [] for day in days}
        for interval in intervals:
            if (day := interval.start.astimezone(MARKET_TIMEZONE).date()) in by_day:
                by_day[day].append(interval)
        answered: dict[date, tuple[float, bool]] = {}
        for day, prices in by_day.items():
            covered = _duration(prices)
            complete = covered >= _length(day)
            if complete and all(interval.total == 0 for interval in prices):
                self.zeros.setdefault(day, (key, prices))
                self.zero_services.setdefault(day, set()).add(key)
                answered[day] = (covered, True)
                continue
            added = bool(prices) and (day not in self.best or covered > _duration(self.best[day][1]))
            if added:
                self.best[day] = (key, prices)
            answered[day] = (covered, added)
            if complete or not self._missing(day, covered):
                self.pending.discard(day)
        return answered

    def _missing(self, day: date, covered: float) -> bool:
        """Return whether an incomplete day is reason enough to ask another service."""
        return self.is_due(day) or (day == self.today + timedelta(days=1) and covered > 0)


def _is_rejection(error: ElectricityPricesApiClientError) -> bool:
    """Return whether a service did not take the credentials."""
    return isinstance(error, ElectricityPricesApiClientAuthenticationError)


def _most_helpful(request: _Request) -> ElectricityPricesApiClientError:
    """
    Return the error that tells the most, where no service delivered.

    Rejected credentials only ask for new ones when no other service has the zone, and a rate limit only asks to wait
    when every service said so.
    """
    errors = list(request.errors.values())
    if all(map(_is_rejection, errors)) and len(errors) == len(request.candidates):
        return errors[0]
    others = [error for error in errors if not _is_rejection(error)]
    if not others:
        msg = "The credentials of a service were rejected, and the other services have no prices"
        return ElectricityPricesApiClientTransientError(msg)
    limits = [error for error in others if isinstance(error, ElectricityPricesApiClientRateLimitError)]
    if len(limits) == len(errors):
        return min(limits, key=lambda error: error.retry_after or 0)

    # A refusal says most, then an answer with an error, then a rate limit, then no answer at all
    def rank(error: ElectricityPricesApiClientError) -> int:
        kinds = (
            ElectricityPricesApiClientPermissionError,
            ElectricityPricesApiClientRateLimitError,
            ElectricityPricesApiClientUnreachableError,
        )
        order = (0, 2, 3)
        return next((place for kind, place in zip(kinds, order, strict=True) if isinstance(error, kind)), 1)

    return min(others, key=rank)


def _remaining(error: ElectricityPricesApiClientError, left: timedelta) -> ElectricityPricesApiClientError:
    """Return the error of a paused service, with what is left of a rate limit."""
    if isinstance(error, ElectricityPricesApiClientRateLimitError):
        return ElectricityPricesApiClientRateLimitError(max(1, int(left.total_seconds())))
    return error


def _spans(days: list[date], apart: timedelta) -> list[list[date]]:
    """Return sorted days in groups for one request each: those no more than `apart` from the one before."""
    spans: list[list[date]] = []
    for day in days:
        if spans and day - spans[-1][-1] <= apart:
            spans[-1].append(day)
        else:
            spans.append([day])
    return spans


def _midnight(day: date) -> datetime:
    """Return where a delivery day begins."""
    return datetime.combine(day, time(), MARKET_TIMEZONE)


def _length(day: date) -> float:
    """Return how many seconds a delivery day has, which has 23 or 25 hours when the clocks change."""
    return _midnight(day + timedelta(days=1)).timestamp() - _midnight(day).timestamp()


def _duration(prices: _Prices) -> float:
    """Return for how many seconds there are prices."""
    return sum(each.end.timestamp() - each.start.timestamp() for each in prices)


def _trim(notes: dict[tuple[str, str, date], tuple[datetime, float]]) -> None:
    """Forget the oldest notes, so that months asked for by an action do not stay in memory."""
    while len(notes) > NOTES_KEPT:
        del notes[next(iter(notes))]
