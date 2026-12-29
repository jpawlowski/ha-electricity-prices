"""What a kilowatt hour costs under the contracts of a market location, for any quarter hour."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

TIME_ZONE = ZoneInfo("Europe/Berlin")
QUARTER_HOUR = timedelta(minutes=15)
CENTS = 100

# For the difference of the grid fee, where Octopus names no VAT
GERMAN_VAT = 0.19

STANDARD = "STANDARD"


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesOctopusGridFee:
    """A net grid fee in cents per kWh, for a window of the day while it is valid."""

    kind: str
    start: time
    end: time
    valid_from: datetime
    valid_to: datetime | None
    cents: float

    @property
    def all_day(self) -> bool:
        """Return whether it has no window of its own."""
        return self.start == self.end

    def valid_on(self, day: date) -> bool:
        """Return whether it is valid when a day begins."""
        moment = datetime.combine(day, time(), TIME_ZONE)
        return self.valid_from <= moment and (self.valid_to is None or moment < self.valid_to)


class ElectricityPricesOctopusAgreement:
    """
    One contract with its price.

    A fixed price and one by time of day follow from rules, for any day of the contract. A dynamic price is only known
    for the quarter hours Octopus lists: today, and tomorrow once the auction is over.
    """

    def __init__(self, node: Mapping[str, Any]) -> None:
        """Read an agreement of the account query."""
        self.start = parse_local(node.get("validFrom"))
        self.end = parse_local(node.get("validTo"))
        self.revoked = node.get("isRevoked") is True
        self.forecast_failed = node.get("forecastFailed") is True
        self._rates = _rates(node.get("unitRateInformation") or {})
        self._forecast = sorted(_forecast(node.get("unitRateForecast") or []))
        code = str((node.get("product") or {}).get("code") or "")
        self.dynamic = bool(self._forecast) or self.forecast_failed or "DYNAMIC" in code.upper()

    @property
    def varies_by_time(self) -> bool:
        """Return whether the price differs by the time of day or with the exchange."""
        return (
            self.dynamic
            or len(self._rates) != 1
            or any(
                rule["activeFromTime"] != rule["activeToTime"]
                for rule in self._rates[0].get("timeslotActivationRules") or []
            )
        )

    def covers(self, moment: datetime) -> bool:
        """Return whether the contract applies at a moment."""
        return (
            not self.revoked
            and self.start is not None
            and self.start <= moment
            and (self.end is None or moment < self.end)
        )

    def overlaps(self, start: datetime, end: datetime) -> bool:
        """Return whether the contract applies anywhere in a range."""
        return (
            not self.revoked and self.start is not None and self.start < end and (self.end is None or start < self.end)
        )

    def cents_at(self, moment: datetime) -> float | None:
        """Return the gross price at a moment inside the contract, or None if it is not known."""
        if self.dynamic:
            index = bisect_right(self._forecast, moment, key=lambda entry: entry[0]) - 1
            if index < 0 or moment >= self._forecast[index][1]:
                return None
            return self._forecast[index][2]
        local = moment.astimezone(TIME_ZONE)
        if (rate := self._rate_at(local.time())) is None:
            return None
        if (gross := _gross_information(rate, local.date())) is not None:
            return float(gross["grossRate"])
        latest = rate.get("latestGrossUnitRateCentsPerKwh")
        return None if latest is None else float(latest)

    def vat_at(self, moment: datetime) -> float:
        """Return the VAT at a moment as a fraction."""
        local = moment.astimezone(TIME_ZONE)
        rate = self._rate_at(local.time()) or next(iter(self._rates), None)
        gross = _gross_information(rate, local.date()) if rate else None
        if gross is None or gross.get("vatRate") is None:
            return GERMAN_VAT
        vat = float(gross["vatRate"])
        return vat / 100 if vat > 1 else vat

    def _rate_at(self, moment: time) -> Mapping[str, Any] | None:
        """Return the rate for a time of day; one without a window applies to the rest of the day."""
        rest = None
        for rate in self._rates:
            windows = [
                (time.fromisoformat(rule["activeFromTime"]), time.fromisoformat(rule["activeToTime"]))
                for rule in rate.get("timeslotActivationRules") or []
            ]
            if any(start != end and in_window(moment, start, end) for start, end in windows):
                return rate
            if rest is None and (not windows or any(start == end for start, end in windows)):
                rest = rate
        return rest


def quarter_hours(
    agreements: list[ElectricityPricesOctopusAgreement],
    fees: Mapping[date, Sequence[ElectricityPricesOctopusGridFee]],
    start: datetime,
    end: datetime,
) -> list[tuple[datetime, float]]:
    """
    Return the gross price in EUR per kWh of every quarter hour from start to end that has one.

    Raises:
        ElectricityPricesApiClientTransientError: If Octopus could not deliver the prices of a dynamic contract.

    """
    current = [agreement for agreement in agreements if agreement.overlaps(start, end)]
    if any(agreement.forecast_failed for agreement in current):
        msg = "Octopus could not deliver the prices of the dynamic tariff right now"
        raise ElectricityPricesApiClientTransientError(msg)

    result: list[tuple[datetime, float]] = []
    seconds = int(QUARTER_HOUR.total_seconds())
    moment = datetime.fromtimestamp(-(-int(start.timestamp()) // seconds) * seconds, UTC)
    while moment < end:
        # Where two overlap, the one that began last has replaced the other
        agreement = max(
            (agreement for agreement in current if agreement.covers(moment)),
            key=lambda agreement: agreement.start or moment,
            default=None,
        )
        if agreement is not None and (cents := agreement.cents_at(moment)) is not None:
            cents += (1 + agreement.vat_at(moment)) * _grid_fee_difference(fees.get(day_of(moment), ()), moment)
            result.append((moment, round(cents / CENTS, 6)))
        moment += QUARTER_HOUR
    return result


def _grid_fee_difference(fees: Sequence[ElectricityPricesOctopusGridFee], moment: datetime) -> float:
    """
    Return how much the net grid fee at a moment differs from the standard one the price of the tariff contains.

    0 where no window applies, and where the standard fee is missing or ambiguous: nothing says then what to compare with.
    """
    valid = [fee for fee in fees if fee.valid_from <= moment and (fee.valid_to is None or moment < fee.valid_to)]
    standard = {fee.cents for fee in valid if fee.kind == STANDARD}
    if len(standard) != 1:
        return 0
    local = moment.astimezone(TIME_ZONE).time()
    active = next((fee for fee in valid if not fee.all_day and in_window(local, fee.start, fee.end)), None)
    return active.cents - standard.pop() if active else 0


def days_that_tell(
    agreements: list[ElectricityPricesOctopusAgreement], now: datetime
) -> tuple[datetime, datetime] | None:
    """
    Return the two days whose prices say whether a market location has one price, or None without any contract.

    Today and tomorrow, or the first two days of the next contract where none applies yet.
    """
    if any(agreement.covers(now) for agreement in agreements):
        moment = now
    else:
        later = [a.start for a in agreements if not a.revoked and a.start and a.start > now]
        if not later:
            return None
        moment = min(later)
    first = datetime.combine(day_of(moment), time(), TIME_ZONE)
    return first, first + timedelta(days=2)


def price_varies(
    agreements: list[ElectricityPricesOctopusAgreement],
    fees: Mapping[date, Sequence[ElectricityPricesOctopusGridFee]] | None,
    now: datetime,
) -> bool | None:
    """
    Return whether the price can differ within the days that tell, or None if nothing says.

    Args:
        agreements: The contracts of a market location.
        fees: The grid fees by time of day of the days that tell, None if they are not known.
        now: The moment.

    """
    if (days := days_that_tell(agreements, now)) is None:
        return None
    moment, end = days
    if any(agreement.overlaps(max(moment, now), end) and agreement.varies_by_time for agreement in agreements):
        return True
    if fees is None:
        return None
    while moment < end:
        if _grid_fee_difference(fees.get(day_of(moment), ()), moment):
            return True
        moment += QUARTER_HOUR
    return False


def parse_grid_fees(nodes: Iterable[Mapping[str, Any]]) -> list[ElectricityPricesOctopusGridFee]:
    """Read the grid fees by time of day."""
    fees = []
    for node in nodes:
        valid_from = parse_local(node.get("validFrom"))
        if valid_from is None:
            continue
        fees.append(
            ElectricityPricesOctopusGridFee(
                kind=str(node["gridFeeKwhRateType"]).upper(),
                start=time.fromisoformat(node["rateTypeIntervalStart"]),
                end=time.fromisoformat(node["rateTypeIntervalEnd"]),
                valid_from=valid_from,
                valid_to=parse_local(node.get("validTo")),
                cents=float(node["gridFeeInCentsPerKwh"]),
            )
        )
    return fees


def day_of(moment: datetime) -> date:
    """Return the German day a moment is in."""
    return moment.astimezone(TIME_ZONE).date()


def in_window(moment: time, start: time, end: time) -> bool:
    """Return whether a time of day is in a window, which can cross midnight or end at it."""
    if start <= end:
        return start <= moment < end
    return moment >= start or moment < end


def parse_local(value: Any) -> datetime | None:
    """Parse a timestamp; one without an offset is German time."""
    if not isinstance(value, str):
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=TIME_ZONE)


def _rates(information: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Return the rates of a contract; a fixed price is a single one without a window."""
    if "rates" in information:
        return [rate for rate in information["rates"] or [] if rate]
    return [information] if information else []


def _forecast(nodes: Iterable[Mapping[str, Any]]) -> list[tuple[datetime, datetime, float]]:
    """Return the listed prices of a dynamic contract in cents."""
    result = []
    for node in nodes:
        start, end = parse_local(node.get("validFrom")), parse_local(node.get("validTo"))
        rate = next(iter(_rates(node.get("unitRateInformation") or {})), {})
        cents = rate.get("latestGrossUnitRateCentsPerKwh")
        if start is not None and end is not None and cents is not None:
            result.append((start, end, float(cents)))
    return result


def _gross_information(rate: Mapping[str, Any], day: date) -> Mapping[str, Any] | None:
    """Return the gross price with the VAT of a day."""
    for entry in rate.get("grossRateInformation") or []:
        first, after = entry.get("date"), entry.get("rateValidToDate")
        if (
            entry.get("grossRate") is not None
            and (not first or date.fromisoformat(first) <= day)
            and (not after or day < date.fromisoformat(after))
        ):
            return entry
    return None
