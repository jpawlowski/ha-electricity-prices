"""What the user reads about a takeover: what is in the way, what to know before, and what to change by hand."""

from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.time_travel import entry_log
from custom_components.electricity_prices.utils.blueprints import async_adopt_selection
from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.translation import async_get_translations

from .identifiers import OLD_DOMAIN
from .note import has_open_conclusion, notice_id
from .references import async_find_references

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .findings import ElectricityPricesReference, ElectricityPricesReferences
    from .old_entries import ElectricityPricesOldAccount

DOCS_URL = "https://jpawlowski.github.io/ha-electricity-prices/user/move-from-tibber-prices"


async def async_get_texts(hass: HomeAssistant, language: str) -> dict[str, str]:
    """Return the texts of this module in a language, by their short key."""
    texts = await async_get_translations(hass, language, "selector", {DOMAIN})
    prefix = f"component.{DOMAIN}.selector.takeover.options."
    return {key.removeprefix(prefix): text for key, text in texts.items() if key.startswith(prefix)}


def format_problems(account: ElectricityPricesOldAccount, texts: Mapping[str, str]) -> str:
    """Return what keeps the homes of an account from being taken over, and what to do about it."""
    names: dict[str, list[str]] = {}
    for home in account.homes:
        if home.problem:
            names.setdefault(home.problem.value, []).append(home.name)
    return "\n".join(f"- **{', '.join(homes)}:** {texts[f'problem_{problem}']}" for problem, homes in names.items())


def format_homes(account: ElectricityPricesOldAccount, without_prices: Sequence[str], texts: Mapping[str, str]) -> str:
    """
    Return the homes of an account and what the user should know about each.

    Args:
        account: The account.
        without_prices: The IDs of the homes that have no prices at the moment.
        texts: The texts of this module.

    """
    lines = []
    for home in account.homes:
        views = len(home.entry.subentries)
        notes = [
            texts["views"].format(count=views) if views else "",
            texts["was_disabled"] if home.is_disabled else "",
            texts["without_prices"] if home.entry.data["home_id"] in without_prices else "",
        ]
        lines.append(f"- **{home.name}**" + "".join(f"\n  - {note}" for note in notes if note))
    return "\n".join(lines)


def format_references(references: ElectricityPricesReferences, texts: Mapping[str, str]) -> str:
    """Return what the user has to change by hand, place by place, and where nobody looked."""
    places: dict[tuple[str, str, str], list[str]] = {}
    for item in references.found:
        places.setdefault((item.place.value, item.owner_name, item.owner), []).append(_format_change(item, texts))
    parts = [
        f"**{texts[f'place_{place}']}: {name}**\n" + "\n".join(f"- {change}" for change in changes)
        for (place, name, _), changes in places.items()
    ]
    if not parts:
        parts.append(texts["nothing_found"])
    if references.unread:
        parts.append(texts["unread"].format(places=", ".join(f"`{place}`" for place in references.unread)))
    parts += [texts["not_searched"], texts["changed_values"]]
    if references.has_old_times:
        parts.append(texts["changed_times"])
    return "\n\n".join(parts)


def _format_change(item: ElectricityPricesReference, texts: Mapping[str, str]) -> str:
    """Return one thing to change."""
    if item.entity_id:
        return texts[item.kind.value].format(found=item.found, use=item.use, entity=item.entity_id)
    text = texts["replace" if item.use else "no_counterpart"].format(found=item.found, use=item.use)
    for change in item.fields:
        # Only the account of an action keeps the name of its field
        key = "account" if change.old == change.new else "field"
        key = key if change.value else f"{key}_to_choose"
        text += f"; {texts[key].format(old=change.old, new=change.new, value=change.value)}"
    return text


@callback
def conclude_takeover(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Do what remains once the homes run here, as soon as every automation, script and dashboard is there."""

    async def conclude(_hass: HomeAssistant) -> None:
        if hass.config_entries.async_get_entry(entry.entry_id) and has_open_conclusion(entry):
            await _async_conclude(hass, entry)

    async_at_started(hass, conclude)


async def _async_conclude(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """
    Do what remains once the homes run here: take the blueprints along and leave a notice with what to change by hand.

    The takeover has succeeded by then, so nothing that fails here may end the setup.
    """
    log = entry_log(entry, LOGGER)
    try:
        await async_adopt_selection(hass, OLD_DOMAIN)
    except Exception:
        log.exception("Could not take over which blueprints are installed")
    try:
        changes = format_references(
            await async_find_references(hass, entry.subentries), await async_get_texts(hass, hass.config.language)
        )
    except Exception:
        log.exception("Could not list what has to be changed by hand")
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        notice_id(entry),
        config_entry_id=entry.entry_id,
        # A notice to read and confirm (see repairs.py)
        is_fixable=True,
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key="takeover_done",
        translation_placeholders={"title": entry.title, "changes": changes},
        data={"entry_id": entry.entry_id},
        learn_more_url=DOCS_URL,
    )
    # An attempt before this one may have told that it did not work
    for subentry_id in entry.subentries:
        ir.async_delete_issue(hass, DOMAIN, _outcome_id(subentry_id))


def _outcome_id(old_id: str) -> str:
    return f"takeover_outcome_{old_id}"


@callback
def report_outcome(hass: HomeAssistant, account: ElectricityPricesOldAccount, outcome: str) -> None:
    """
    Tell how an attempt that did not succeed ended, to a user who closed the dialog.

    Args:
        hass: Home Assistant.
        account: The account that was to be taken over.
        outcome: `takeover_failed` or `takeover_unfinished`.

    """
    ir.async_create_issue(
        hass,
        DOMAIN,
        _outcome_id(account.homes[0].entry.entry_id),
        is_fixable=True,
        is_persistent=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=outcome,
        learn_more_url=DOCS_URL,
    )
