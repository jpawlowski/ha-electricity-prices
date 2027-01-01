"""The components a household usually pays in a country, to start its list with, and what has changed about them since."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from math import isclose
from typing import Any

from .components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentArea as Area,
    ElectricityPricesComponentKind as Kind,
)
from .official_fees import (
    MARKETS,
    UNKNOWN_MARKET,
    ElectricityPricesMarket,
    ElectricityPricesOfficialAmount,
    ElectricityPricesOfficialFee,
)

PAST = timedelta(days=14)
"""How long an amount that ended stays in the list. The price levels need the days before today as well."""


@dataclass(frozen=True, slots=True)
class ElectricityPricesNewAmount:
    """An official amount that follows one in the list of a user."""

    fee: ElectricityPricesOfficialFee
    value: float
    start: date


def get_component_template(
    country: str | None, zone: str | None, currency: str, included: Collection[str], today: date
) -> list[dict[str, Any]]:
    """
    Return the usual components of a country that a source does not contain, in the way they are stored.

    What is the same for everybody has its official amount. The rest has none, so it is for the user to enter.

    Args:
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        zone: The code of the price zone, or None if unknown.
        currency: ISO 4217 code of the prices. Amounts in another one are left out.
        included: The kinds the prices of the source contain.
        today: The day the list is for.

    """
    market = MARKETS.get(country or "", UNKNOWN_MARKET)
    fees = [fee for fee in _fees_in(market, zone) if fee.part == Kind.VAT or fee.part not in included]
    if all(fee.part == Kind.VAT for fee in fees):
        return []
    return [
        entry for fee in fees for entry in _entries(fee, today, known=fee.in_percent or currency == market.currency)
    ]


def has_official_amounts(country: str | None, currency: str) -> bool:
    """Return whether the table can price the taxes and levies of a country, in the currency of the prices."""
    market = MARKETS.get(country or "", UNKNOWN_MARKET)
    return currency == market.currency and _has_amounts(market)


def get_area_template(
    area: Area, country: str | None, zone: str | None, currency: str, included: Collection[str]
) -> list[dict[str, Any]]:
    """
    Return the usual components of an area that a source does not contain, in the way they are stored.

    Official amounts come with all their dates, so a list that is filled with them makes the same prices as they do.

    Args:
        area: The area.
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        zone: The code of the price zone, or None if unknown.
        currency: ISO 4217 code of the prices. Amounts in another one are left out.
        included: The kinds the prices of the source contain.

    """
    market = MARKETS.get(country or "", UNKNOWN_MARKET)
    return [
        entry
        for fee in _fees_in(market, zone)
        if (fee.part == Kind.VAT or fee.part not in included) and _area_of(fee, market) == area
        for entry in _dated_entries(fee, known=fee.in_percent or currency == market.currency)
    ]


@lru_cache(maxsize=64)
def get_official_components(
    country: str | None, zone: str | None, currency: str, included: frozenset[str]
) -> tuple[ElectricityPricesComponent, ...]:
    """Return the official taxes and levies with all their dates, or none without a table, see `get_area_template()`."""
    if not has_official_amounts(country, currency):
        return ()
    entries = get_area_template(Area.TAXES, country, zone, currency, included)
    return tuple(ElectricityPricesComponent.from_dict(entry, Area.TAXES) for entry in entries)


def find_new_amounts(
    components: Iterable[Mapping[str, Any]], country: str | None, zone: str | None, currency: str, today: date
) -> list[ElectricityPricesNewAmount]:
    """
    Return the official amounts that follow those still in a list.

    An entry is known by its amount, so this also finds what the user typed in. It counts as long as nothing ends it
    before the next amount starts.

    Args:
        components: The stored components.
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        zone: The code of the price zone, or None if unknown.
        currency: ISO 4217 code of the prices.
        today: The day to look from: of several later amounts, the one of today is returned, else the next one.

    """
    market = MARKETS.get(country or "", UNKNOWN_MARKET)
    parsed = [ElectricityPricesComponent.from_dict(component) for component in components]
    result = []
    for fee in _fees_in(market, zone):
        if not fee.in_percent and currency != market.currency:
            continue
        for index, amount in enumerate(fee.amounts[:-1]):
            end = fee.amounts[index + 1].start
            assert end is not None
            if not any(_still_has(part, fee, amount.value, end) for part in parsed):
                continue
            later = fee.amounts[index + 1 :]
            new = next((each for each in reversed(later) if each.start and each.start <= today), later[0])
            if new.start and new.value != amount.value:
                result.append(ElectricityPricesNewAmount(fee, new.value, new.start))
    return list({(new.fee.kind, new.fee.name, new.start): new for new in result}.values())


def find_ended_amounts(
    components: Iterable[Mapping[str, Any]], country: str | None, zone: str | None, currency: str, today: date
) -> list[tuple[ElectricityPricesOfficialFee, ElectricityPricesOfficialAmount]]:
    """
    Return the official amounts in a list whose time is over, while nobody has looked up what follows.

    An entry is known by its amount, as in `find_new_amounts()`. It is settled once the user ends it on the last day of
    the amount, also where the next entry has the same amount.

    Args:
        components: The stored components.
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        zone: The code of the price zone, or None if unknown.
        currency: ISO 4217 code of the prices.
        today: The day to look from.

    """
    market = MARKETS.get(country or "", UNKNOWN_MARKET)
    parsed = [ElectricityPricesComponent.from_dict(component) for component in components]
    return [
        (fee, amount)
        for fee in _fees_in(market, zone)
        if fee.in_percent or currency == market.currency
        for amount in fee.amounts[-1:]
        if amount.end
        and amount.end < today
        and any(_still_has(part, fee, amount.value, amount.end + timedelta(days=1)) for part in parsed)
    ]


def find_open_entries(components: Iterable[Mapping[str, Any]], included: Collection[str]) -> list[Mapping[str, Any]]:
    """
    Return the entries that wait for an amount, one of each kind and name.

    An entry for some hours or months may stay empty while another one of its kind and name has an amount.

    Args:
        components: The stored components.
        included: The kinds the prices of the source contain, which need no entry.

    """
    entries = [entry for entry in components if entry["kind"] == Kind.VAT or entry["kind"] not in included]
    filled = {(entry["kind"], entry.get("name")) for entry in entries if entry.get("value") is not None}
    missing = {(entry["kind"], entry.get("name")): entry for entry in reversed(entries)}
    return [entry for key, entry in reversed(missing.items()) if key not in filled]


def get_feed_in_template(country: str | None, *, has_exchange_price: bool) -> list[dict[str, Any]]:
    """Return the usual feed-in payment: a fixed one where that is the rule, else the bare exchange price."""
    if has_exchange_price and country != "DE":
        return []
    return [{"kind": Kind.FIXED_ENERGY.value, "vat": False}]


def _fees_in(market: ElectricityPricesMarket, zone: str | None) -> list[ElectricityPricesOfficialFee]:
    """Return the fees of a price zone. Where it is unknown, one that depends on it has no amount."""
    if zone is not None:
        return [fee for fee in market.fees if fee.zones is None or zone in fee.zones]
    fees = {(fee.part, fee.name if fee.zones is None else "", str(fee.limits)): fee for fee in market.fees}
    return [fee if fee.zones is None else ElectricityPricesOfficialFee(kind=fee.part) for fee in fees.values()]


def _has_amounts(market: ElectricityPricesMarket) -> bool:
    """Return whether somebody has looked up amounts of a country."""
    return any(fee.amounts for fee in market.fees)


def _area_of(fee: ElectricityPricesOfficialFee, market: ElectricityPricesMarket) -> Area:
    """Return the area of a fee. Where the table has amounts, a fee without one depends on the place."""
    if fee.kind == Kind.MARGIN:
        return Area.SUPPLIER
    taxes = bool(fee.amounts) if _has_amounts(market) else fee.kind != Kind.GRID_FEE
    return Area.TAXES if taxes else Area.GRID


def _dated_entries(fee: ElectricityPricesOfficialFee, *, known: bool) -> list[dict[str, Any]]:
    """Return a fee as entries of a list, one for each amount, or a single one without."""
    entry: dict[str, Any] = {"kind": fee.kind.value, "vat": True, **fee.limits}
    if not fee.amounts or not known:
        return [entry | ({"name": fee.name} if fee.name else {})]
    ends = [amount.start - timedelta(days=1) for amount in fee.amounts[1:] if amount.start]
    return [
        entry
        | ({"name": f"{fee.name}{_span(amount.start, end)}"} if fee.name else {})
        | {"value": amount.value}
        | {key: day.isoformat() for key, day in (("valid_from", amount.start), ("valid_to", end)) if day}
        for amount, end in zip(fee.amounts, [*ends, None], strict=True)
    ]


def _entries(fee: ElectricityPricesOfficialFee, today: date, *, known: bool) -> list[dict[str, Any]]:
    """Return a fee as entries of the list, one for each amount from shortly before today on."""
    entry: dict[str, Any] = {"kind": fee.kind.value, "vat": True, **fee.limits}
    if not fee.amounts or not known:
        return [entry | ({"name": fee.name} if fee.name else {})]

    result = []
    ends = [amount.start - timedelta(days=1) for amount in fee.amounts[1:] if amount.start]
    for amount, end in zip(fee.amounts, [*ends, None], strict=True):
        if end and end < today - PAST:
            continue
        # The oldest one in the list also stands for the time before it, as far as the fee existed then
        start = amount.start if result or amount is fee.amounts[0] else None
        dates = {"valid_from": start, "valid_to": end}
        result.append(
            entry
            | ({"name": f"{fee.name}{_span(start, end)}"} if fee.name else {})
            | {"value": amount.value}
            | {key: day.isoformat() for key, day in dates.items() if day}
        )
    return result


def _span(start: date | None, end: date | None) -> str:
    """Return when an amount applies as an addition to its name, in years where it changes with the year."""
    if start is None and end is None:
        return ""
    first = "" if start is None else str(start.year if (start.month, start.day) == (1, 1) else start)
    last = "" if end is None else str(end.year if (end.month, end.day) == (12, 31) else end)
    return f" ({first})" if first == last else f" ({f'{first} – {last}'.strip()})"


def _still_has(part: ElectricityPricesComponent, fee: ElectricityPricesOfficialFee, value: float, end: date) -> bool:
    """Return whether an entry is this amount of a fee and still counts on the day from which it does not hold."""
    return (
        part.kind == fee.kind
        and part.value is not None
        and isclose(part.value, value, rel_tol=1e-6, abs_tol=1e-9)
        and (fee.in_percent or part.vat)
        and (part.valid_from is None or part.valid_from < end)
        and (part.valid_to is None or part.valid_to >= end)
    )
