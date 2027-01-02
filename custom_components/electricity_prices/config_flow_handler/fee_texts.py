"""What the dialogs say about fees and taxes: official amounts, hints on what is missing, and how the price adds up."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import (
    CONF_FEED_IN,
    DOMAIN,
    format_price_unit_base,
    format_price_unit_subunit,
)
from custom_components.electricity_prices.logic.price.components import (
    PERCENT_KINDS,
    ElectricityPricesComponentArea as Area,
    ElectricityPricesComponentKind as Kind,
)
from custom_components.electricity_prices.logic.price.official_fees import MARKETS, ElectricityPricesOfficialFee
from custom_components.electricity_prices.logic.price.templates import (
    find_ended_amounts,
    find_new_amounts,
    find_open_entries,
    get_area_template,
    get_current_amounts,
)
from custom_components.electricity_prices.utils.price_settings import (
    AREA_KEYS,
    ElectricityPricesFeesPlace,
    area_entries,
    fees_missing,
    lacks_fees,
    uses_automatic_taxes,
    wants_bare_price,
)
from homeassistant.util import dt as dt_util

from .schemas.price_components import FEED_IN_KINDS_LABELS, PRICE_KINDS, kind_label
from .validators import find_high_amounts

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import date, datetime

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis
    from custom_components.electricity_prices.logic.price.components import ElectricityPricesPriceModel

DECIMAL_MARKS = {"de": ",", "nb": ",", "nl": ",", "sv": ","}
DATE_FORMATS = {"de": "%d.%m.%Y", "nb": "%d.%m.%Y", "nl": "%d-%m-%Y"}
AMOUNTS_URL = "https://jpawlowski.github.io/ha-electricity-prices/user/official-amounts"


def fees_text(texts: Mapping[str, str], key: str, **values: Any) -> str:
    """Return a text about fees from the `selector` translations, with its placeholders filled in."""
    return texts[f"component.{DOMAIN}.selector.fees.options.{key}"].format(**values)


def format_amount(amount: float, currency: str, language: str) -> str:
    """Return an amount per kWh in the main unit of its currency, however small, without zeros at the end."""
    return f"{_format_number(amount, language)} {format_price_unit_base(currency)}"


def format_day(day: date, language: str) -> str:
    """Return a date the way the language writes it."""
    return day.strftime(DATE_FORMATS.get(language, "%Y-%m-%d"))


def unit_placeholders(currency: str) -> dict[str, str]:
    """Return the unit amounts are entered in, and the one that bills often use instead."""
    return {"unit": format_price_unit_base(currency), "subunit": format_price_unit_subunit(currency)}


def included_text(basis: ElectricityPricesPriceBasis, texts: Mapping[str, str]) -> str:
    """Return what the prices of a source contain already, and whether that is only a guess."""
    notes = f"component.{DOMAIN}.selector.price_basis.options"
    parts = [kind_label(texts, kind) for kind in Kind if kind in basis.includes]
    included = ", ".join(parts) or texts[f"{notes}.nothing"]
    return included if basis.confirmed else f"{included} {texts[f'{notes}.unconfirmed']}"


def automatic_taxes_text(
    basis: ElectricityPricesPriceBasis, place: ElectricityPricesFeesPlace, texts: Mapping[str, str], language: str
) -> str:
    """Return the official taxes and levies of today, each with its last day and what is known to follow."""
    lines = []
    where = (place.country, place.zone, place.currency)
    for current in get_current_amounts(*where, basis.includes, dt_util.now().date()):
        values = {
            "name": current.fee.name or kind_label(texts, current.fee.kind),
            "amount": _format_value(current.fee, current.value, place, language),
        }
        key = "amount"
        if current.end:
            key = "amount_until"
            values["end"] = format_day(current.end, language)
        if current.following is not None:
            key = "amount_then"
            values["following"] = _format_value(current.fee, current.following, place, language)
        lines.append(f"- {fees_text(texts, key, **values)}")
    return fees_text(texts, "automatic", amounts="\n".join(lines), **_checked(place, language))


def own_taxes_text(
    entries: Iterable[Mapping[str, Any]],
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
    *,
    saved: bool,
) -> str:
    """
    Return what the user should know about an own list of taxes and levies.

    Args:
        entries: The list.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        language: The language of the texts, for numbers and dates.
        saved: Whether the user has saved the list before, or sees what it was filled with.

    """
    entries = list(entries)
    notes = []
    if not place.has_official_amounts:
        notes.append(fees_text(texts, "no_table"))
    elif not saved:
        notes.append(fees_text(texts, "defaults", **_checked(place, language)))
    notes += _changes(entries, place, texts, language)
    today = dt_util.now().date().isoformat()
    if any((entry.get("valid_to") or today) < today for entry in entries):
        notes.append(fees_text(texts, "past"))
    return "\n\n".join(notes)


def fees_hint(
    options: Mapping[str, Any],
    basis: ElectricityPricesPriceBasis,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
) -> str:
    """
    Return what the user should know about the fees of a home, or an empty text.

    That is fees that are missing, as a whole or one by one, official amounts that changed or ended, and amounts so high
    that they were most likely entered in cents, also those of the feed-in price.

    Args:
        options: The settings of the home.
        basis: What the prices of its source contain.
        place: Where the household pays its fees.
        texts: The `selector` translations of the integration.
        language: The language of the texts, for numbers and dates.

    """
    automatic = uses_automatic_taxes(options, place)
    areas = [area for area in Area if not (automatic and area == Area.TAXES)]
    entered = [entry for area in areas for entry in options.get(AREA_KEYS[area]) or ()]
    feed_in = (options.get(CONF_FEED_IN) or {}).get("components") or []
    high = [
        f"{entry.get('name') or kind_label(texts, entry['kind'], kinds)} ({format_amount(amount, place.currency, language)})"
        for entries, kinds in ((entered, PRICE_KINDS), (feed_in, FEED_IN_KINDS_LABELS))
        for entry, amount in find_high_amounts(entries, place.currency)
    ]
    result = []
    if high:
        result.append(fees_text(texts, "high", entries=", ".join(high), **unit_placeholders(place.currency)))
    if wants_bare_price(options, basis):
        return "\n\n".join(result)
    if fees_missing(options, basis):
        result.append(fees_text(texts, "missing"))
    elif lacks_fees(basis):
        entries = [entry for area in areas for entry in area_entries(options, area, basis, place)]
        if waiting := find_open_entries(entries, basis.includes):
            names = dict.fromkeys(entry.get("name") or kind_label(texts, entry["kind"]) for entry in waiting)
            result.append(fees_text(texts, "open", entries=", ".join(names)))
    if automatic:
        official = get_area_template(Area.TAXES, place.country, place.zone, place.currency, basis.includes)
        if ended := _ended(official, place, texts, language):
            result.append(fees_text(texts, "ended_automatic", changes=ended))
    else:
        result += _changes(options.get(AREA_KEYS[Area.TAXES]) or (), place, texts, language)
    return "\n\n".join(result)


def price_example(
    model: ElectricityPricesPriceModel,
    current: tuple[datetime, float, float | None] | None,
    source: str,
    currency: str,
    texts: Mapping[str, str],
    language: str,
) -> str:
    """
    Return how the price right now adds up, area by area as in the menu: without VAT, as amounts are entered, then the VAT.

    Args:
        model: How the price follows from that of the source.
        current: The moment, the price of the source and the one at the exchange, or None if there is no price.
        source: The name of the source.
        currency: ISO 4217 code of the prices.
        texts: The `selector` translations of the integration.
        language: The language of the texts, for numbers.

    """
    if current is None:
        return "–"
    percent = model.vat_percent(current[0])
    total = sum(amount for _, amount in model.parts(*current))
    net = model.parts(*current, with_vat=False)
    lines: dict[Area | None, list[str]] = {None: [], **{area: [] for area in Area}}
    for part, amount in net:
        name = source if part is None else part.name or kind_label(texts, part.kind)
        has_vat = Kind.VAT in model.included if part is None else not part.vat and _is_amount(part.kind)
        label = fees_text(texts, "gross", name=name) if percent and has_vat else name
        lines[part and part.area].append(f"- {label}: {format_amount(round(amount, 5), currency, language)}")
    if vat := round(total - sum(amount for _, amount in net), 5):
        label = f"{kind_label(texts, Kind.VAT)} ({_format_number(percent, language)} %)"
        lines[Area.TAXES].append(f"- {label}: {format_amount(vat, currency, language)}")
    blocks = [
        "\n".join([f"**{fees_text(texts, f'area_{area}')}**\n", *of_area] if area else of_area)
        for area, of_area in lines.items()
        if of_area
    ]
    return "\n\n".join([*blocks, f"**= {format_amount(round(total, 5), currency, language)}**"])


def _is_amount(kind: Kind) -> bool:
    """Return whether the value of a kind is an amount, which can contain VAT."""
    return kind not in PERCENT_KINDS


def _changes(
    entries: Iterable[Mapping[str, Any]],
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
) -> list[str]:
    """Return which official amounts in a list have a successor or ended without one. The list is never changed."""
    entries = list(entries)
    where = (place.country, place.zone, place.currency, dt_util.now().date())
    newer = [_line(new.fee, new.start, new.value, place, texts, language) for new in find_new_amounts(entries, *where)]
    changes = {"outdated": "\n".join(newer), "ended": _ended(entries, place, texts, language)}
    return [fees_text(texts, key, changes=lines) for key, lines in changes.items() if lines]


def _ended(
    entries: Iterable[Mapping[str, Any]], place: ElectricityPricesFeesPlace, texts: Mapping[str, str], language: str
) -> str:
    """Return the official amounts in a list that ended without a known successor, one line each."""
    found = find_ended_amounts(entries, place.country, place.zone, place.currency, dt_util.now().date())
    return "\n".join(
        _line(fee, amount.end, amount.value, place, texts, language) for fee, amount in found if amount.end
    )


def _line(
    fee: ElectricityPricesOfficialFee,
    day: date,
    value: float,
    place: ElectricityPricesFeesPlace,
    texts: Mapping[str, str],
    language: str,
) -> str:
    """Return an official amount with the day it starts or ends."""
    name = fee.name or kind_label(texts, fee.kind)
    return f"- {name}, {format_day(day, language)}: {_format_value(fee, value, place, language)}"


def _checked(place: ElectricityPricesFeesPlace, language: str) -> dict[str, str]:
    """Return when the amounts of a country were compared with their sources, and where the sources are listed."""
    return {"date": format_day(MARKETS[place.country or ""].checked, language), "url": AMOUNTS_URL}


def _format_value(
    fee: ElectricityPricesOfficialFee, value: float, place: ElectricityPricesFeesPlace, language: str
) -> str:
    """Return an official amount with its unit."""
    return f"{_format_number(value, language)} %" if fee.in_percent else format_amount(value, place.currency, language)


def _format_number(value: float, language: str) -> str:
    """Return a number without zeros at the end."""
    return f"{value:.6f}".rstrip("0").rstrip(".").replace(".", DECIMAL_MARKS.get(language, "."))
