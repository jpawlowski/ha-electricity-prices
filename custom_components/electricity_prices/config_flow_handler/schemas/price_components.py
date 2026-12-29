"""Form for the list of price components, and its way to and from what is stored."""

from collections.abc import Collection, Iterable, Mapping
from typing import Any

import probatio

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.logic.price.components import (
    EXCHANGE_KINDS,
    PERCENT_KINDS,
    ElectricityPricesComponentKind,
)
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
)

CONF_COMPONENTS = "components"


def _label(texts: Mapping[str, str], selector: str, option: str) -> str:
    """Return the translated text of an option."""
    return texts.get(f"component.{DOMAIN}.selector.{selector}.options.{option}", option)


def kind_label(texts: Mapping[str, str], kind: str) -> str:
    """Return the translated name of a kind of component."""
    return _label(texts, "price_component_kind", kind)


def automatic_name(component: Mapping[str, Any], texts: Mapping[str, str]) -> str:
    """Return a name that says what an entry is and when it applies: the list shows nothing else but the value."""
    parts = [kind_label(texts, component["kind"]), *(component.get("windows") or ())]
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


def get_price_components_schema(
    entered: list[dict[str, Any]], *, has_exchange_price: bool, texts: Mapping[str, str]
) -> probatio.Schema:
    """
    Return the form.

    Args:
        entered: The components in the units of the form, see `to_form()`.
        has_exchange_price: Whether the source tells the price at the exchange, which some kinds need.
        texts: The `selector` translations of the integration.

    """
    kinds = [kind for kind in ElectricityPricesComponentKind if has_exchange_price or kind not in EXCHANGE_KINDS]
    number = NumberSelector(NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any"))
    fields: dict[str, tuple[Selector, bool]] = {
        "kind": (_select(kinds, "price_component_kind", texts), True),
        "name": (TextSelector(), False),
        "value": (number, False),
        "threshold": (number, False),
        "vat": (BooleanSelector(), False),
        "windows": (TextSelector(TextSelectorConfig(multiple=True)), False),
        "weekdays": (_select(map(str, range(7)), "weekdays", texts, multiple=True), False),
        "months": (_select(map(str, range(1, 13)), "months", texts, multiple=True), False),
        "valid_from": (DateSelector(), False),
        "valid_to": (DateSelector(), False),
    }
    if not has_exchange_price:
        del fields["threshold"]
    specified = {
        key: ObjectSelectorField(selector=selector, required=required) for key, (selector, required) in fields.items()
    }
    # Without it, the switch of a new entry shows off, while a missing value counts as on
    specified["vat"]["default"] = True
    return probatio.Schema(
        {
            probatio.Optional(CONF_COMPONENTS, description={"suggested_value": entered}): ObjectSelector(
                ObjectSelectorConfig(
                    fields=specified,
                    multiple=True,
                    label_field="name",
                    description_field="value",
                    translation_key="price_component",
                )
            )
        }
    )


def to_form(stored: Iterable[Mapping[str, Any]], display_factor: int, texts: Mapping[str, str]) -> list[dict[str, Any]]:
    """Return stored components with their amounts in the display unit, each with a name."""
    return [{"name": automatic_name(part, texts), **_convert(part, display_factor)} for part in stored]


def from_form(
    entered: Iterable[Mapping[str, Any]], display_factor: int, texts: Mapping[str, str], shown: Collection[str]
) -> list[dict[str, Any]]:
    """
    Return entered components with their amounts in the base unit of the currency, without what was left empty.

    An automatic name is not stored, so it follows what the user changes about the entry.

    Args:
        entered: The components as the form returns them.
        display_factor: How many display units one base unit has.
        texts: The `selector` translations of the integration.
        shown: The automatic names the form was opened with.

    """
    result = []
    for component in entered:
        kept = {key: value for key, value in component.items() if value not in (None, "", [])}
        if "windows" in kept:
            kept["windows"] = [text for text in kept["windows"] if text.strip()]
        if kept.get("name") in {*shown, automatic_name(kept, texts)}:
            del kept["name"]
        result.append(_convert({"vat": True, **kept}, 1 / display_factor))
    return result


def _convert(component: Mapping[str, Any], factor: float) -> dict[str, Any]:
    """Multiply the amounts of a component; a percentage stays what it is."""
    amounts: Collection[str] = ("threshold",) if component["kind"] in PERCENT_KINDS else ("value", "threshold")
    return {key: round(float(value) * factor, 8) if key in amounts else value for key, value in component.items()}
