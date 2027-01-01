"""What a household pays, worked out from the price of the source and what it does not contain."""

from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import ElectricityPricesPricePart, ElectricityPricesTibberProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.config_flow_handler.schemas import from_form, to_form
from custom_components.electricity_prices.config_flow_handler.validators import validate_price_components
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesComponentArea,
    ElectricityPricesComponentKind,
    ElectricityPricesDailyWindow,
    ElectricityPricesPriceModel,
)
from custom_components.electricity_prices.logic.price.official_fees import MARKETS
from custom_components.electricity_prices.logic.price.templates import (
    find_ended_amounts,
    find_new_amounts,
    find_open_entries,
    get_area_template,
    get_component_template,
    get_official_components,
    has_official_amounts,
)
from custom_components.electricity_prices.logic.price.value_change import change_from, get_entries_from

AREA = ElectricityPricesComponentArea
BERLIN = ZoneInfo("Europe/Berlin")
TODAY = date(2027, 1, 1)
TUESDAY = datetime(2026, 12, 29, 12, tzinfo=BERLIN)
ALL = frozenset({"grid_fee", "energy_tax", "levy", "margin", "vat"})


def model(*components: dict[str, Any], included: frozenset[str] = frozenset()) -> ElectricityPricesPriceModel:
    """Return a model from stored components."""
    return ElectricityPricesPriceModel(
        components=tuple(map(ElectricityPricesComponent.from_dict, components)), included=included
    )


@pytest.mark.unit
def test_sources_and_components_use_the_same_words() -> None:
    """A part the source contains is recognised by its word."""
    assert set(ElectricityPricesPricePart) <= set(ElectricityPricesComponentKind)


@pytest.mark.unit
def test_nothing_entered_leaves_the_price() -> None:
    """There are no components the user did not enter, and an entry without a value changes nothing."""
    assert not model().changes_price
    assert not model({"kind": "grid_fee"}).changes_price
    assert not model({"kind": "vat", "value": 19}, included=ALL).changes_price
    assert model().price(TUESDAY, 0.08825, 0.08825) == 0.08825


@pytest.mark.unit
@pytest.mark.parametrize(
    ("spot", "expected"),
    [pytest.param(0.10, 0.36295, id="positive"), pytest.param(-0.10, 0.11305, id="negative")],
)
def test_components_add_up_and_vat_comes_last(spot: float, expected: float) -> None:
    """(0.10 * 1.05 + 0.15 + 0.05) * 1.19, and the same markup in percent on a negative price."""
    prices = model(
        {"kind": "markup", "value": 5},
        {"kind": "margin", "value": 0.15},
        {"kind": "grid_fee", "value": 0.05},
        {"kind": "vat", "value": 19},
    )

    assert prices.price(TUESDAY, spot, spot) == pytest.approx(expected)


@pytest.mark.unit
def test_what_the_source_contains_counts_once() -> None:
    """The entries stay, for a source that does not contain them; a source with VAT gets it on the additions only."""
    components = (
        {"kind": "margin", "value": 0.02},
        {"kind": "markup", "value": 5},
        {"kind": "energy_tax", "value": 0.36},
        {"kind": "vat", "value": 25},
    )
    swedish_tibber = ElectricityPricesTibberProvider.price_basis("SE")

    assert model(*components, included=frozenset(swedish_tibber.includes)).price(TUESDAY, 1.0, 0.7) == pytest.approx(
        1.45
    )
    assert model(*components, included=ALL).price(TUESDAY, 1.0, 0.7) == 1.0
    assert model(*components).price(TUESDAY, 0.7, 0.7) == pytest.approx((0.7 * 1.05 + 0.02 + 0.36) * 1.25)


@pytest.mark.unit
def test_an_amount_can_be_entered_with_vat() -> None:
    """Price sheets for households often state gross amounts."""
    prices = model({"kind": "grid_fee", "value": 0.119, "vat": False}, {"kind": "vat", "value": 19})
    assert prices.price(TUESDAY, 0.1, 0.1) == pytest.approx(0.238)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("spot", "supported", "fixed"),
    [
        pytest.param(1.79, 1.1125, 0.5625, id="above-the-threshold"),
        pytest.param(0.79, 0.9875, 0.5625, id="at-the-threshold"),
        pytest.param(-0.1, -0.125, 0.5625, id="negative"),
    ],
)
def test_norwegian_support(spot: float, supported: float, fixed: float) -> None:
    """The state pays 90 % of what is above 79 øre, or the price is 45 øre; never both. All of it with VAT."""
    support = {"kind": "support", "value": 90, "threshold": 0.79}
    norgespris = {"kind": "fixed_energy", "value": 0.45}
    vat = {"kind": "vat", "value": 25}

    assert model(support, vat).price(TUESDAY, spot, spot) == pytest.approx(supported)
    assert model(support, norgespris, vat).price(TUESDAY, spot, spot) == pytest.approx(fixed)


@pytest.mark.unit
def test_a_fixed_price_can_be_entered_with_vat() -> None:
    """It replaces the exchange price together with the VAT on it, so the result does not follow the exchange."""
    fixed = {"kind": "fixed_energy", "value": 0.5625, "vat": False}
    norwegian_tibber = frozenset({"margin", "vat"})
    for spot in (0.1, 1.0):
        assert model(fixed, {"kind": "vat", "value": 25}).price(TUESDAY, spot, spot) == pytest.approx(0.5625)
        with_tibber = model(fixed, {"kind": "vat", "value": 25}, included=norwegian_tibber)
        assert with_tibber.price(TUESDAY, spot * 1.25, spot) == pytest.approx(0.5625)
    assert model({"kind": "fixed_energy", "value": 0}).changes_price


@pytest.mark.unit
def test_an_entry_without_a_value_replaces_nothing() -> None:
    """The template of Norway has a day fee; filling in the general one must not make days free. A real 0 does."""
    general, day = {"kind": "grid_fee", "value": 0.21}, {"kind": "grid_fee", "windows": ["06:00-22:00"]}
    assert model(general, day).price(TUESDAY, 0, 0) == 0.21
    assert model(general, {**day, "value": 0}).price(TUESDAY, 0, 0) == 0


@pytest.mark.unit
def test_dates_replace_where_only_one_can_apply() -> None:
    """A temporary VAT rate takes the place of the general one; two levies are two levies."""
    december = {"valid_from": "2026-12-01", "valid_to": "2026-12-31"}
    assert model({"kind": "vat", "value": 19}, {"kind": "vat", "value": 7, **december}).price(TUESDAY, 1, 1) == 1.07
    assert model({"kind": "levy", "value": 0.1}, {"kind": "levy", "value": 0.2, **december}).price(TUESDAY, 0, 0) == 0.3


@pytest.mark.unit
def test_kinds_that_need_the_exchange_price_do_nothing_without_it() -> None:
    """A source with nothing but a total cannot support them."""
    prices = model({"kind": "support", "value": 90, "threshold": 0.1}, {"kind": "grid_fee", "value": 0.05})
    assert prices.price(TUESDAY, 0.3, None) == pytest.approx(0.35)


NORWAY = (
    {"kind": "grid_fee", "value": 0.10},
    {"kind": "grid_fee", "value": 0.20, "windows": ["06:00-22:00"], "weekdays": ["0", "1", "2", "3", "4"]},
    {"kind": "grid_fee", "value": 0.30, "months": ["1"], "windows": ["22:00-06:00"]},
)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("moment", "fee"),
    [
        pytest.param(datetime(2026, 12, 29, 6, 0), 0.20, id="day-starts"),
        pytest.param(datetime(2026, 12, 29, 21, 59), 0.20, id="within-its-last-quarter-hour"),
        pytest.param(datetime(2026, 12, 29, 22, 0), 0.10, id="night"),
        pytest.param(datetime(2026, 12, 26, 12, 0), 0.10, id="saturday"),
        pytest.param(datetime(2027, 1, 4, 5, 45), 0.30, id="winter-night-after-midnight"),
        pytest.param(datetime(2026, 12, 31, 23, 45), 0.10, id="before-the-month"),
    ],
)
def test_a_limited_entry_replaces_the_general_one(moment: datetime, fee: float) -> None:
    """By time of day, day of the week and month."""
    assert model(*NORWAY).price(moment.replace(tzinfo=BERLIN), 0, 0) == pytest.approx(fee)


def _home(
    country: str, zone: str, *, manual: bool = False, **lists: list[dict[str, Any]]
) -> ElectricityPricesPriceModel:
    """Return the model of a home with these lists and the official taxes, automatic or as the list they fill."""
    currency = MARKETS[country].currency
    entered = [
        ElectricityPricesComponent.from_dict(entry, area)
        for area in ElectricityPricesComponentArea
        for entry in lists.get(area, [])
    ]
    taxes = get_official_components(country, zone, currency, frozenset())
    if manual:
        template = get_area_template(AREA.TAXES, country, zone, currency, frozenset())
        taxes = [ElectricityPricesComponent.from_dict(entry, AREA.TAXES) for entry in template]
    return ElectricityPricesPriceModel(components=(*entered, *taxes))


@pytest.mark.unit
def test_an_entry_replaces_only_what_is_in_its_area() -> None:
    """An own levy for the evening leaves the official ones. Of VAT only one counts, and that of the user wins."""
    evening = {"kind": "levy", "value": 0.01, "windows": ["12:00-13:00"]}
    official = 0.0205 + 0.00446 + 0.00941 + 0.01559
    assert _home("DE", "DE-LU", grid=[evening]).price(TUESDAY, 0, 0) == pytest.approx(
        (official + 0.01) * 1.19, abs=1e-6
    )
    assert _home("DE", "DE-LU", grid=[{"kind": "vat", "value": 7}]).price(TUESDAY, 0, 0) == pytest.approx(
        official * 1.07, abs=1e-6
    )
    # The Irish VAT has a date, which must not let it win
    assert _home("IE", "IE-SEM", grid=[{"kind": "vat", "value": 0}]).price(TUESDAY, 1, 1) == 1


@pytest.mark.unit
def test_automatic_taxes_follow_the_year_and_count_on_all_that_was_entered() -> None:
    """Without anything saved. The Spanish tax is a share of the margin as well."""
    germany = _home("DE", "DE-LU")
    for day, net in ((date(2026, 12, 31), 4.996), (TODAY, 3.721), (date(2028, 1, 1), 5.671)):
        moment = datetime.combine(day, time(12), tzinfo=BERLIN)
        assert germany.price(moment, 0, 0) == pytest.approx(net / 100 * 1.19, abs=1e-6), day

    spain = _home("ES", "ES", supplier=[{"kind": "margin", "value": 0.02}])
    moment = datetime(2027, 1, 9, 11, tzinfo=ZoneInfo("Europe/Madrid"))
    net = 0.02 + 0.000071 + 0.003079
    assert spain.price(moment, 0, 0) == pytest.approx(net * 1.0511269632 * 1.21, abs=1e-6)


@pytest.mark.unit
def test_every_fee_is_in_one_area_and_switching_automatic_off_keeps_every_price() -> None:
    """Also for the past. What has no amount is not among the taxes, unless nobody has looked up the country."""
    for zone in ZONES.values():
        for country in set(zone.all_countries) & MARKETS.keys():
            currency = MARKETS[country].currency
            lists = {
                area: get_area_template(area, country, zone.code, currency, frozenset())
                for area in ElectricityPricesComponentArea
            }
            assert [entry["kind"] for entry in lists["supplier"]] == ["margin"], country
            assert all(entry.get("value") is None for entry in lists["grid"]), country
            assert validate_price_components(lists["taxes"]) is None, zone.code
            if has_official_amounts(country, currency):
                assert all(entry.get("value") is not None for entry in lists["taxes"]), zone.code
            for day in (date(2025, 9, 1), date(2026, 9, 1), TODAY, date(2029, 1, 1)):
                moment = datetime.combine(day, time(12), tzinfo=BERLIN)
                prices = [_home(country, zone.code, manual=manual).price(moment, 0.1, 0.1) for manual in (False, True)]
                assert prices[0] == prices[1], (zone.code, day)
    assert not get_official_components("SE", "SE3", "EUR", frozenset())
    assert not get_official_components(None, None, "EUR", frozenset())
    assert {part.kind for part in get_official_components("ES", "ES", "EUR", frozenset({"energy_tax"}))} == {
        "grid_fee",
        "levy",
        "vat",
    }


@pytest.mark.unit
def test_new_values_from_a_day() -> None:
    """The day before keeps its price, later entries stay as long as the user leaves them, and equal ones stay whole."""
    day = date(2027, 3, 1)
    stored = [
        {"kind": "margin", "value": 0.01, "vat": True, "valid_to": "2026-06-30"},
        {"kind": "margin", "value": 0.02, "vat": True, "valid_from": "2026-07-01", "valid_to": "2027-06-30"},
        {"kind": "margin", "value": 0.03, "vat": True, "valid_from": "2027-07-01"},
        {"kind": "bonus", "value": 0.005, "vat": True},
        {"kind": "other", "vat": True},
    ]
    entered = get_entries_from(stored, day)
    assert entered == stored[1:]
    assert change_from(stored, entered, day) == stored

    entered[0]["value"] = 0.04
    changed = change_from(stored, entered, day)

    def price(entries: list[dict[str, Any]], at: date) -> float:
        return model(*entries).price(datetime.combine(at, time(12), tzinfo=BERLIN), 0.1, 0.1)

    for before in (date(2026, 6, 30), date(2026, 7, 1), date(2027, 2, 28), date(2027, 7, 1)):
        assert price(changed, before) == price(stored, before), before
    assert price(changed, day) == price(changed, date(2027, 6, 30)) == pytest.approx(0.135)
    assert changed.count(stored[3]) == 1
    assert price(change_from(stored, [], day), date(2027, 7, 1)) == 0.1


@pytest.mark.unit
def test_new_values_keep_a_percentage_of_everything_above_it_right() -> None:
    """Before and after the day, whichever of the two changed."""
    margin = {"kind": "margin", "value": 0.1, "vat": True}
    share = {"kind": "percentage", "value": 10, "vat": True}
    for entered, after in (([{**margin, "value": 0.2}, share], 0.22), ([margin, {**share, "value": 20}], 0.12)):
        prices = model(*change_from([margin, share], entered, TODAY))
        assert prices.price(TUESDAY, 0, 0) == pytest.approx(0.11)
        assert prices.price(datetime(2027, 1, 1, tzinfo=BERLIN), 0, 0) == pytest.approx(after)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("components", "expected"),
    [
        pytest.param(
            [{"kind": "grid_fee", "value": 0.08}, {"kind": "percentage", "value": 7, "base": ["grid_fee"]}],
            (0.1 + 0.08 * 1.07) * 1.2,
            id="vienna",
        ),
        pytest.param(
            [
                {"kind": "margin", "value": 0.01},
                {"kind": "percentage", "value": 5.11269632},
                {"kind": "grid_fee", "value": 0.03},
            ],
            (0.11 * 1.0511269632 + 0.03) * 1.2,
            id="everything-above-it",
        ),
        pytest.param(
            [{"kind": "percentage", "value": 10}, {"kind": "percentage", "value": 10}],
            0.121 * 1.2,
            id="on-a-percentage",
        ),
        pytest.param(
            [
                {"kind": "grid_fee", "value": 0.08, "vat": False},
                {"kind": "percentage", "value": 10, "base": ["grid_fee"], "vat": False},
            ],
            0.1 * 1.2 + 0.088,
            id="follows-an-amount-without-vat",
        ),
        pytest.param(
            [{"kind": "percentage", "value": 10}, {"kind": "fixed_energy", "value": 0.2}],
            0.2 * 1.1 * 1.2,
            id="above-the-fixed-price",
        ),
        pytest.param([{"kind": "percentage", "value": 10, "base": ["levy"]}], 0.1 * 1.2, id="on-nothing"),
        pytest.param(
            [
                {"kind": "fixed_energy", "value": 0.2},
                {"kind": "grid_fee", "value": 0.5},
                {"kind": "percentage", "value": 10, "base": ["energy"]},
            ],
            (0.2 * 1.1 + 0.5) * 1.2,
            id="a-fixed-price-is-the-energy",
        ),
    ],
)
def test_percentages_on_a_subtotal(components: list[dict[str, Any]], expected: float) -> None:
    """Where VAT is in the list makes no difference."""
    vat = {"kind": "vat", "value": 20}
    for order in ([*components, vat], [vat, *components]):
        assert model(*order).price(TUESDAY, 0.1, 0.1) == pytest.approx(expected, abs=1e-6)


@pytest.mark.unit
def test_a_percentage_works_on_a_price_with_vat() -> None:
    """10 % of Tibber's net price plus VAT is 10 % of its price; what it contains already is no base of its own."""
    parts = ({"kind": "grid_fee", "value": 0.5}, {"kind": "vat", "value": 19})
    everything = {"kind": "percentage", "value": 10}
    assert model(*parts, everything, included=ALL).price(TUESDAY, 0.3, 0.1) == pytest.approx(0.33)
    assert model(*parts, {**everything, "base": ["grid_fee"]}, included=ALL).price(TUESDAY, 0.3, 0.1) == 0.3


@pytest.mark.unit
def test_amounts_change_with_the_year() -> None:
    """The German electricity tax falls for 2027; both rates are in the list at the same time."""
    prices = model(
        {"kind": "energy_tax", "value": 0.0205, "valid_to": "2026-12-31"},
        {"kind": "energy_tax", "value": 0.001, "valid_from": "2027-01-01", "valid_to": "2027-12-31"},
    )

    assert prices.price(datetime(2026, 12, 31, 23, 45, tzinfo=BERLIN), 0, 0) == 0.0205
    assert prices.price(datetime(2027, 1, 1, tzinfo=BERLIN), 0, 0) == 0.001


@pytest.mark.unit
def test_the_parts_make_up_the_price() -> None:
    """The settings page shows them one by one."""
    prices = model({"kind": "grid_fee", "value": 0.1}, {"kind": "bonus", "value": 0.02}, {"kind": "vat", "value": 25})

    parts = [(part.kind if part else None, round(amount, 6)) for part, amount in prices.parts(TUESDAY, 0.2, 0.2)]

    assert parts == [(None, 0.25), ("grid_fee", 0.125), ("bonus", -0.025)]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("components", "error"),
    [
        pytest.param(NORWAY, None, id="fine"),
        pytest.param([*NORWAY, {"kind": "grid_fee", "windows": ["7:00-9:00"]}], None, id="empty-entry"),
        pytest.param([{"kind": "grid_fee", "windows": ["6-8"]}], "invalid_window", id="no-window"),
        pytest.param(
            [{"kind": "levy", "valid_from": "2027-01-01", "valid_to": "2026-01-01"}], "invalid_validity", id="dates"
        ),
        pytest.param([{"kind": "support", "value": 90}], "missing_threshold", id="support"),
        pytest.param([*NORWAY, {**NORWAY[1], "windows": ["21:00-23:00"]}], "overlapping_components", id="overlap"),
        pytest.param([*NORWAY, {**NORWAY[1], "weekdays": ["5", "6"]}], None, id="other-days"),
        pytest.param([*NORWAY, {**NORWAY[1], "kind": "levy"}], None, id="other-kind"),
        pytest.param([{"kind": "vat", "value": 19}, {"kind": "vat", "value": 7}], "overlapping_components", id="vat"),
        pytest.param([{"kind": "levy", "value": 1}, {"kind": "levy", "value": 2}], None, id="two-levies"),
        pytest.param(
            [
                {**NORWAY[1], "weekdays": ["0"], "valid_from": "2027-01-01", "valid_to": "2027-01-10"},
                {**NORWAY[1], "weekdays": ["0"], "valid_from": "2027-01-10", "valid_to": "2027-01-31"},
            ],
            None,
            id="share-only-a-sunday",
        ),
        pytest.param(
            [{**NORWAY[1], "valid_to": "2026-12-31"}, {**NORWAY[1], "valid_from": "2027-01-01"}], None, id="other-year"
        ),
    ],
)
def test_mistakes_are_found(components: list[dict[str, Any]], error: str | None) -> None:
    """Two limited entries of a kind at the same time are one: nothing says which counts."""
    assert validate_price_components(components) == error


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "stored"),
    [("17:00-20:00", "17:00-20:00"), (" 7:15 – 9:00 ", "07:15-09:00"), ("22:00-24:00", "22:00-24:00")],
)
def test_a_window_is_read_leniently(text: str, stored: str) -> None:
    """Spaces, a dash and a missing zero are no mistake."""
    assert str(ElectricityPricesDailyWindow.parse(text)) == stored


@pytest.mark.unit
@pytest.mark.parametrize(
    "text", ["", "17:00", "17-20", "17:00-17:00", "17:10-20:00", "17:00-25:00", "24:00-02:00", "a-b"]
)
def test_what_is_no_window_is_refused(text: str) -> None:
    """Also what would cut a quarter hour in two."""
    with pytest.raises(ValueError, match=r"."):
        ElectricityPricesDailyWindow.parse(text)


TEXTS = {
    f"component.electricity_prices.selector.{selector}.options.{option}": label
    for selector, option, label in (
        ("price_component_kind", "grid_fee", "Grid fee"),
        ("price_component_kind", "support", "Support"),
        ("weekdays", "5", "Sat"),
        ("weekdays", "0", "Mon"),
        ("months", "10", "Oct"),
        ("months", "3", "Mar"),
    )
}


@pytest.mark.unit
def test_entries_are_named_after_what_they_are() -> None:
    """The list shows nothing but the name and the value; a span can cross the end of the week or the year."""
    stored = [
        {
            "kind": "grid_fee",
            "value": 0.1,
            "windows": ["17:00-21:00"],
            "weekdays": ["5", "6", "0"],
            "months": ["10", "11", "12", "1", "2", "3"],
        }
    ]
    assert [entry["name"] for entry in to_form(stored, TEXTS)] == ["Grid fee, 17:00-21:00, Sat – Mon, Oct – Mar"]


@pytest.mark.unit
def test_the_form_keeps_amounts_and_forgets_automatic_names() -> None:
    """However small they are. A name the user gave stays."""
    stored = [
        {"vat": True, "kind": "support", "value": 90, "threshold": 0.79},
        {"vat": False, "kind": "grid_fee", "value": 0.0815, "name": "Grid fee, Elvia"},
        {"vat": True, "kind": "grid_fee", "value": 0.000071},
    ]

    shown = to_form(stored, TEXTS)

    assert [(entry["value"], entry.get("threshold")) for entry in shown] == [
        (90, 0.79),
        (0.0815, None),
        (0.000071, None),
    ]
    assert shown[2]["name"] == "Grid fee"
    assert from_form(shown, TEXTS, stored) == stored


@pytest.mark.unit
def test_templates_leave_out_what_the_source_contains() -> None:
    """They come without amounts, and with nothing to do they are empty."""
    german, swedish = (ElectricityPricesTibberProvider.price_basis(country) for country in ("DE", "SE"))

    assert _template("DE", included=german.includes) == []
    kinds = [entry["kind"] for entry in _template("SE", "SE3", included=swedish.includes)]
    assert list(dict.fromkeys(kinds)) == ["grid_fee", "energy_tax", "vat"]


def _template(
    country: str | None, zone: str | None = None, day: date = TODAY, included: frozenset[str] = frozenset()
) -> list[dict[str, Any]]:
    currency = MARKETS[country].currency if country in MARKETS else "EUR"
    return get_component_template(country, zone, currency, included, day)


def _added(template: list[dict[str, Any]], moment: datetime) -> float:
    """Return what a template adds to an exchange price of zero, VAT included."""
    return model(*template).price(moment, 0, 0)


@pytest.mark.unit
def test_the_official_amounts_fit_together() -> None:
    """In every zone and around every change: nothing overlaps, and the amounts are in the currency of the zone."""
    assert {country for zone in ZONES.values() for country in zone.all_countries} >= MARKETS.keys()
    for zone in ZONES.values():
        for country in set(zone.all_countries) & MARKETS.keys():
            market = MARKETS[country]
            assert market.currency == zone.currency, country
            fees = [fee for fee in market.fees if fee.zones is None or zone.code in fee.zones]
            assert [fee.kind for fee in fees].count("vat") == 1, zone.code
            for fee in fees:
                starts = [amount.start for amount in fee.amounts]
                assert all(starts[1:]), (country, fee.name)
                assert starts[1:] == sorted(set(starts[1:])), (country, fee.name)
                assert not starts or starts[0] is None or starts == sorted(starts), (country, fee.name)
                assert not any(amount.end for amount in fee.amounts[:-1]), (country, fee.name)
                assert all(a.end > (a.start or date.min) for a in fee.amounts if a.end), (country, fee.name)
                # An amount per MWh or in cents that was not converted would stand out
                limit = 100 if fee.in_percent else 1
                assert all(abs(amount.value) < limit for amount in fee.amounts), (country, fee.name)
                assert all(amount.source.startswith("https://") for amount in fee.amounts), (country, fee.name)
            changes = {amount.start for fee in fees for amount in fee.amounts if amount.start}
            for day in {TODAY, *changes, *(change + timedelta(days=30) for change in changes)}:
                template = _template(country, zone.code, day)
                assert validate_price_components(template) is None, (zone.code, day)
                assert find_new_amounts(template, country, zone.code, market.currency, day) == [], (zone.code, day)


@pytest.mark.unit
def test_the_official_amounts_change_with_the_day() -> None:
    """The list of a new home covers the last days and what is already decided."""
    template = _template("DE")
    for day, net in ((date(2026, 12, 31), 4.996), (TODAY, 3.721), (date(2028, 1, 1), 5.671)):
        moment = datetime.combine(day, time(12), tzinfo=BERLIN)
        assert _added(template, moment) == pytest.approx(net / 100 * 1.19, abs=1e-6), day

    later = _template("DE", day=date(2027, 3, 1))
    assert len(later) < len(template)
    assert _added(later, datetime(2026, 1, 5, 12, tzinfo=BERLIN)) > 0


@pytest.mark.unit
def test_the_tolls_of_spain_and_its_tax_on_them() -> None:
    """The limited entries replace the general one of their kind, and the tax counts on all of it before VAT."""
    template, madrid = _template("ES", "ES"), ZoneInfo("Europe/Madrid")
    for moment, net in (
        (datetime(2027, 1, 4, 11, tzinfo=madrid), 0.030961 + 0.061581),
        (datetime(2027, 1, 4, 15, tzinfo=madrid), 0.015197 + 0.012316),
        (datetime(2027, 1, 4, 3, tzinfo=madrid), 0.000071 + 0.003079),
        (datetime(2027, 1, 9, 11, tzinfo=madrid), 0.000071 + 0.003079),
    ):
        assert _added(template, moment) == pytest.approx(net * 1.0511269632 * 1.21, abs=1e-5), moment


@pytest.mark.unit
def test_what_depends_on_the_place_is_not_guessed() -> None:
    """Within a country by zone, and nothing in a currency the amounts are not in."""

    def values(template: list[dict[str, Any]], kind: str) -> set[float | None]:
        return {entry.get("value") for entry in template if entry["kind"] == kind}

    assert values(_template("SE", "SE3"), "energy_tax") == {0.36, 0.362}
    assert values(_template("SE", "SE2"), "energy_tax") == values(_template("SE"), "energy_tax") == {None}
    assert values(_template("NO", "NO4"), "energy_tax") == values(_template("NO"), "vat") == {None}
    assert values(_template("NO", "NO4"), "vat") == {0}
    foreign = get_component_template("SE", "SE3", "EUR", frozenset(), TODAY)
    assert values(foreign, "energy_tax") == {None}
    assert values(foreign, "vat") == {25}


@pytest.mark.unit
def test_newer_official_amounts_are_found_and_the_list_stays() -> None:
    """Whoever typed in the old amount is told as well, until the old entry ends."""
    old = {"kind": "energy_tax", "value": 0.0205, "vat": True}

    def found(*entries: dict[str, Any], day: date = TODAY) -> list[tuple[str, float, date]]:
        return [(new.fee.name, new.value, new.start) for new in find_new_amounts(entries, "DE", "DE-LU", "EUR", day)]

    assert found(old) == [("Stromsteuer", 0.001, TODAY)]
    assert found({**old, "valid_to": "2026-12-31"}) == []
    assert found({**old, "value": 0.03}) == found({**old, "vat": False}) == []
    cut = {**old, "value": 0.001, "valid_from": "2027-01-01"}
    assert found(cut) == [("Stromsteuer", 0.0205, date(2028, 1, 1))]
    assert found(old, day=date(2028, 1, 1)) == []


@pytest.mark.unit
def test_an_amount_that_ended_without_a_successor_is_reported() -> None:
    """Otherwise the cut of the Danish tax would go on unnoticed; ending the entry settles it."""
    template = _template("DK", "DK1")

    def ended(entries: list[dict[str, Any]], day: date) -> set[str]:
        return {fee.name for fee, _ in find_ended_amounts(entries, "DK", "DK1", "DKK", day)}

    assert ended(template, date(2027, 12, 31)) == set()
    assert ended(template, date(2028, 1, 1)) == {"Elafgift", "Energinet systemtarif", "Energinet nettarif"}
    cut = {"kind": "energy_tax", "value": 0.008, "vat": True}
    assert ended([cut], date(2028, 1, 1)) == {"Elafgift"}
    settled = [{**cut, "valid_to": "2027-12-31"}, {**cut, "valid_from": "2028-01-01"}]
    assert ended(settled, date(2028, 1, 1)) == set()


@pytest.mark.unit
def test_entries_that_wait_for_an_amount() -> None:
    """The times of a fee may stay empty once one entry of it has an amount; a fee of another name may not."""
    day = {"kind": "grid_fee", "windows": ["06:00-22:00"]}
    tax = {"kind": "energy_tax", "value": 0.1}
    local = {"kind": "levy", "name": "Konzessionsabgabe"}

    assert find_open_entries([{"kind": "grid_fee"}, day, tax], frozenset()) == [{"kind": "grid_fee"}]
    assert find_open_entries([{"kind": "grid_fee", "value": 0}, day, tax], frozenset()) == []
    assert find_open_entries([{"kind": "levy", "value": 0.01, "name": "KWKG-Umlage"}, local], frozenset()) == [local]
    assert find_open_entries([local], frozenset({"levy"})) == []
