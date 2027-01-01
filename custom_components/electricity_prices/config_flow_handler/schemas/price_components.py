"""Form for the list of price components, and its way to and from what is stored."""

from collections.abc import Collection, Iterable, Mapping
from datetime import date
from typing import Any

import probatio

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_FORECAST_SERVER,
    CONF_HOURLY_BILLING,
    DOMAIN,
)
from custom_components.electricity_prices.logic.feed_in_periods import DEFAULT_MIN_PERIOD_LENGTH, DEFAULT_SHARE
from custom_components.electricity_prices.logic.price.components import (
    BASE_ENERGY,
    BASE_KINDS,
    EXCHANGE_KINDS,
    FEED_IN_KINDS,
    ElectricityPricesComponentArea as Area,
    ElectricityPricesComponentKind as Kind,
)
from custom_components.electricity_prices.utils.price_settings import AREA_KEYS
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    ObjectSelectorConfig,
    ObjectSelectorField,
    SelectOptionDict,
    Selector,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

CONF_COMPONENTS = "components"
CONF_FIRST_DAY = "first_day"

_EVERYWHERE = frozenset({Kind.PERCENTAGE, Kind.OTHER})
AREA_KINDS = {
    Area.SUPPLIER: _EVERYWHERE | {Kind.MARGIN, Kind.MARKUP, Kind.BONUS, Kind.FIXED_ENERGY},
    # In Norway, the grid company settles the support and the fixed price of the state, whoever the supplier is
    Area.GRID: _EVERYWHERE | {Kind.GRID_FEE, Kind.ENERGY_TAX, Kind.LEVY, Kind.SUPPORT, Kind.FIXED_ENERGY},
    Area.TAXES: _EVERYWHERE | {Kind.ENERGY_TAX, Kind.LEVY, Kind.GRID_FEE, Kind.SUPPORT, Kind.VAT},
}
"""The kinds each list offers."""

PRICE_KINDS = "price_component_kind"
FEED_IN_KINDS_LABELS = "feed_in_component_kind"
"""The selectors with the names of the kinds."""
OPEN_MARK = "✏️ "
"""Before the name of an entry the household has to fill in, as the list shows nothing for a missing amount."""


def _label(texts: Mapping[str, str], selector: str, option: str) -> str:
    """Return the translated text of an option."""
    return texts.get(f"component.{DOMAIN}.selector.{selector}.options.{option}", option)


def kind_label(texts: Mapping[str, str], kind: str, kinds: str = PRICE_KINDS) -> str:
    """Return the translated name of a kind of component, which differs between a price to pay and one to get."""
    return _label(texts, kinds, kind)


def automatic_name(component: Mapping[str, Any], texts: Mapping[str, str], kinds: str = PRICE_KINDS) -> str:
    """Return a name that says what an entry is and when it applies: the list shows nothing else but the value."""
    parts = [kind_label(texts, component["kind"], kinds), *(component.get("windows") or ())]
    for key, first, count in (("weekdays", 0, 7), ("months", 1, 12)):
        parts += _spans({int(value) for value in component.get(key) or ()}, first, count, texts, key)
    parts += [f"{component.get('valid_from') or ''} – {component.get('valid_to') or ''}".strip()] * any(
        component.get(key) for key in ("valid_from", "valid_to")
    )
    return ", ".join(parts)


def _spans(values: set[int], first: int, count: int, texts: Mapping[str, str], selector: str) -> list[str]:
    """Return days or months as spans, also across the end of the week or the year: October – March."""

    def following(value: int) -> int:
        return (value - first + 1) % count + first

    starts = [
        value for value in sorted(values) if following(value - 2 if value > first else first + count - 2) not in values
    ]
    result = []
    for start in starts:
        end = start
        while following(end) in values and following(end) != start:
            end = following(end)
        names = dict.fromkeys((_label(texts, selector, str(start)), _label(texts, selector, str(end))))
        result.append(" – ".join(names))
    return result


def _select(
    options: Iterable[str], translation_key: str, texts: Mapping[str, str], *, multiple: bool = False
) -> SelectSelector:
    """Return a selector with its labels in place: the frontend does not translate the options inside of a list."""
    labels = [SelectOptionDict(value=option, label=_label(texts, translation_key, option)) for option in options]
    return SelectSelector(SelectSelectorConfig(options=labels, multiple=multiple, mode=SelectSelectorMode.DROPDOWN))


def _select_base(kinds: Iterable[str], kinds_labels: str, texts: Mapping[str, str]) -> SelectSelector:
    """Return the selector for what a percentage refers to: the energy and kinds of components."""
    labels = [
        SelectOptionDict(value=BASE_ENERGY, label=_label(texts, "price_component_base", BASE_ENERGY)),
        *(SelectOptionDict(value=kind, label=kind_label(texts, kind, kinds_labels)) for kind in kinds),
    ]
    return SelectSelector(SelectSelectorConfig(options=labels, multiple=True, mode=SelectSelectorMode.DROPDOWN))


def get_price_components_schema(
    entered: Mapping[Area, list[dict[str, Any]]],
    *,
    automatic: bool | None,
    hourly: bool | None,
    has_exchange_price: bool,
    vat_in_grid: bool,
    texts: Mapping[str, str],
) -> probatio.Schema:
    """
    Return the form for what the household pays.

    Args:
        entered: The areas to show with their components for the form, see `to_form()`.
        automatic: Whether the official taxes count, or None for a page without that switch.
        hourly: Whether the contract bills by the hour, or None for a page without that switch.
        has_exchange_price: Whether the source tells the price at the exchange, which some kinds need.
        vat_in_grid: Whether the VAT depends on the household, so its list for the grid offers it.
        texts: The `selector` translations of the integration.

    """
    offered = [kind for kind in Kind if has_exchange_price or kind not in EXCHANGE_KINDS]

    def component_list(area: Area) -> ObjectSelector:
        kinds = AREA_KINDS[area] | ({Kind.VAT} if area == Area.GRID and vat_in_grid else set())
        return _component_list([kind for kind in offered if kind in kinds], PRICE_KINDS, texts, offered)

    return probatio.Schema(
        {
            **(
                {}
                if automatic is None
                else {probatio.Required(CONF_AUTOMATIC_TAXES, default=automatic): BooleanSelector()}
            ),
            **{
                probatio.Optional(AREA_KEYS[area], description={"suggested_value": entries}): component_list(area)
                for area, entries in entered.items()
            },
            **({} if hourly is None else {probatio.Required(CONF_HOURLY_BILLING, default=hourly): BooleanSelector()}),
        }
    )


def get_first_day_schema(day: date) -> probatio.Schema:
    """Return the form for the day from which new values count."""
    return probatio.Schema({probatio.Required(CONF_FIRST_DAY, default=day.isoformat()): DateSelector()})


def get_bare_price_schema(answers: list[str], chosen: str) -> probatio.Schema:
    """Return the form that says whether only the price at the exchange counts."""
    return probatio.Schema(
        {
            probatio.Required(CONF_FEES_ANSWER, default=chosen): SelectSelector(
                SelectSelectorConfig(options=answers, translation_key="fees_answer", mode=SelectSelectorMode.LIST)
            )
        }
    )


def get_feed_in_schema(
    stored: Mapping[str, Any], entered: list[dict[str, Any]], *, has_exchange_price: bool, texts: Mapping[str, str]
) -> probatio.Schema:
    """
    Return the form for what the household gets for feeding into the grid.

    Args:
        stored: The settings of the feed-in price.
        entered: Its components for the form.
        has_exchange_price: Whether the source tells the price at the exchange.
        texts: The `selector` translations of the integration.

    """
    kinds = [kind for kind in FEED_IN_KINDS if has_exchange_price or kind != Kind.MARKUP]
    switches = ("hourly", "stops_when_negative", "never_negative") if has_exchange_price else ("never_negative",)
    return probatio.Schema(
        {
            probatio.Required("enabled", default=bool(stored.get("enabled"))): BooleanSelector(),
            probatio.Optional(CONF_COMPONENTS, description={"suggested_value": entered}): _component_list(
                kinds, FEED_IN_KINDS_LABELS, texts, kinds
            ),
            **{probatio.Required(key, default=bool(stored.get(key))): BooleanSelector() for key in switches},
            probatio.Required(
                "period_min_length", default=int(stored.get("period_min_length", DEFAULT_MIN_PERIOD_LENGTH))
            ): NumberSelector(
                NumberSelectorConfig(
                    min=15, max=240, step=15, unit_of_measurement="min", mode=NumberSelectorMode.SLIDER
                )
            ),
            probatio.Required("period_share", default=int(stored.get("period_share", DEFAULT_SHARE))): NumberSelector(
                NumberSelectorConfig(min=5, max=50, step=5, unit_of_measurement="%", mode=NumberSelectorMode.SLIDER)
            ),
        }
    )


def get_price_forecast_schema(*, enabled: bool, server: str) -> probatio.Schema:
    """Return the form for the price forecast."""
    return probatio.Schema(
        {
            probatio.Required("enabled", default=enabled): BooleanSelector(),
            probatio.Optional(CONF_FORECAST_SERVER, description={"suggested_value": server}): TextSelector(
                TextSelectorConfig(type=TextSelectorType.URL)
            ),
        }
    )


def _component_list(
    kinds: Collection[str], kinds_labels: str, texts: Mapping[str, str], bases: Collection[str]
) -> ObjectSelector:
    """Return the list of components of these kinds, whose percentages can refer to the kinds in `bases`."""
    number = NumberSelector(NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any"))
    selectors: dict[str, Selector] = {
        "kind": _select(kinds, kinds_labels, texts),
        "name": TextSelector(),
        "value": number,
        "vat": BooleanSelector(),
        **({"threshold": number} if Kind.SUPPORT in kinds else {}),
        "base": _select_base([kind for kind in BASE_KINDS if kind in bases], kinds_labels, texts),
        "windows": TextSelector(TextSelectorConfig(multiple=True)),
        "weekdays": _select(map(str, range(7)), "weekdays", texts, multiple=True),
        "months": _select(map(str, range(1, 13)), "months", texts, multiple=True),
        "valid_from": DateSelector(),
        "valid_to": DateSelector(),
    }
    fields = {key: ObjectSelectorField(selector=item, required=key == "kind") for key, item in selectors.items()}
    # Without it, the switch of a new entry shows off, while a missing value counts as on
    fields["vat"]["default"] = True
    return ObjectSelector(
        ObjectSelectorConfig(
            fields=fields,
            multiple=True,
            label_field="name",
            description_field="value",
            translation_key="price_component",
        )
    )


def to_form(
    stored: Iterable[Mapping[str, Any]], texts: Mapping[str, str], kinds: str = PRICE_KINDS
) -> list[dict[str, Any]]:
    """Return stored components for the form, each with a name. Their amounts stay in the main unit of the currency."""
    result = [{"name": automatic_name(part, texts, kinds), **part} for part in stored]
    for part in result:
        if part.get("value") is None and kinds == PRICE_KINDS:
            part["name"] = f"{OPEN_MARK}{part['name']}"
    return result


def from_form(
    entered: Iterable[Mapping[str, Any]],
    texts: Mapping[str, str],
    stored: Iterable[Mapping[str, Any]],
    kinds: str = PRICE_KINDS,
) -> list[dict[str, Any]]:
    """
    Return entered components the way they are stored, without what was left empty.

    An automatic name is not stored, so it follows what the user changes about the entry.

    Args:
        entered: The components as the form returns them.
        texts: The `selector` translations of the integration.
        stored: The components the form was opened with, whose automatic names it returns.
        kinds: The selector with the names of the kinds.

    """
    shown = {automatic_name(component, texts, kinds) for component in stored}
    result = []
    for component in entered:
        kept = {key: value for key, value in component.items() if value not in (None, "", [])}
        if "windows" in kept:
            kept["windows"] = [text for text in kept["windows"] if text.strip()]
        if "name" in kept:
            kept["name"] = kept["name"].removeprefix(OPEN_MARK)
        if kept.get("name") in {*shown, automatic_name(kept, texts, kinds)}:
            del kept["name"]
        result.append({"vat": True, **kept})
    return result
