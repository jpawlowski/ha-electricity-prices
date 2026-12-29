"""The components a household usually pays in a country, to start the list with. The values are for the user to enter, except VAT."""

from collections.abc import Collection
from typing import Any

from .components import ElectricityPricesComponentKind as Kind

# On household electricity, in percent, in December 2026. Households in the north of Norway pay none
_VAT = {
    "AT": 20,
    "BE": 6,
    "CH": 8.1,
    "CZ": 21,
    "DE": 19,
    "DK": 25,
    "EE": 24,
    "FI": 25.5,
    "FR": 20,
    "HU": 27,
    "IT": 10,
    "LT": 21,
    "LU": 8,
    "LV": 21,
    "NL": 21,
    "NO": 25,
    "PL": 23,
    "SE": 25,
    "SI": 22,
}

_SUMMER = [str(month) for month in range(4, 10)]
_WINTER = [str(month) for month in (1, 2, 3, 10, 11, 12)]
_WORKDAYS = [str(day) for day in range(5)]

_GRID_FEE: dict[str, tuple[dict[str, Any], ...]] = {
    # Sommer-Nieder-Arbeitspreis
    "AT": ({}, {"windows": ["10:00-16:00"], "months": _SUMMER}),
    # Tarifmodel 3.0: lavlast, højlast and spidslast; the last two differ by season
    "DK": (
        {"windows": ["00:00-06:00"]},
        *(
            {"windows": windows, "months": months}
            for months in (_WINTER, _SUMMER)
            for windows in (["06:00-17:00", "21:00-24:00"], ["17:00-21:00"])
        ),
    ),
    # Day on workdays, the rest is night and weekend; the usual split, though every grid company sets its own
    "NO": ({}, {"windows": ["06:00-22:00"], "weekdays": _WORKDAYS}),
}
"""Grid fees with the same times in most of a country; elsewhere there is one without times."""


def get_component_template(country: str | None, included: Collection[str]) -> list[dict[str, Any]]:
    """
    Return the usual components of a country that a source does not contain, in the units of the form.

    Args:
        country: ISO 3166-1 alpha-2 code, or None if unknown.
        included: The kinds the prices of the source contain.

    """
    missing = [kind for kind in (Kind.MARGIN, Kind.GRID_FEE, Kind.ENERGY_TAX, Kind.LEVY) if kind not in included]
    if not missing:
        return []
    result: list[dict[str, Any]] = []
    for kind in missing:
        limits = _GRID_FEE.get(country or "", ({},)) if kind == Kind.GRID_FEE else ({},)
        result += [{"kind": kind.value, "vat": True, **limit} for limit in limits]
    if vat := _VAT.get(country or ""):
        result.append({"kind": Kind.VAT.value, "value": vat})
    return result


def get_feed_in_template(country: str | None, *, has_exchange_price: bool) -> list[dict[str, Any]]:
    """Return the usual feed-in payment: a fixed one where that is the rule, else the bare exchange price."""
    if has_exchange_price and country != "DE":
        return []
    return [{"kind": Kind.FIXED_ENERGY.value, "vat": False}]
