"""The question for fees and taxes at the end of a setup with exchange prices, and the hint while they are missing."""

from datetime import datetime
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import (
    CONF_FEES_ANSWER,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_PRICE_COMPONENTS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .test_smard import serve_smard

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

CHOICES = ["fees_components", "fees_later", "fees_bare"]
GRID_FEE = {"kind": "grid_fee", "value": 0.1, "vat": True}
VAT = {"kind": "vat", "value": 19}
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"
MISTAKES = [
    pytest.param([{**GRID_FEE, "windows": ["late"]}], "invalid_window", id="window"),
    pytest.param([{**GRID_FEE, "valid_from": "2027-02-01", "valid_to": "2027-01-01"}], "invalid_validity", id="days"),
    pytest.param([{"kind": "support", "value": 90}], "missing_threshold", id="threshold"),
    pytest.param([{"kind": "vat", "value": 19}, {"kind": "vat", "value": 7}], "overlapping_components", id="overlap"),
]


@pytest.fixture(autouse=True)
def exchange_prices(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Answer SMARD with a week of one price, for a Home Assistant in Germany."""
    serve_smard(aioclient_mock, datetime(2026, 12, 23, tzinfo=ZoneInfo("Europe/Berlin")), [100.0] * (7 * 96))
    hass.config.country = "DE"


async def _setup(hass: HomeAssistant, *zones: str) -> dict[str, Any]:
    """Go through the setup of exchange prices until what follows the services."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"homes": list(zones)})
    return dict(await flow.async_configure(result["flow_id"], {"service_1": "smard"}))


async def _choose(hass: HomeAssistant, result: dict[str, Any], choice: str) -> dict[str, Any]:
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": choice}))


async def _created(hass: HomeAssistant, result: dict[str, Any]) -> ConfigEntry:
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


def _options(entry: ConfigEntry) -> list[dict[str, Any]]:
    return [dict(subentry.data[CONF_OPTIONS]) for subentry in entry.subentries.values()]


async def _menu(hass: HomeAssistant, entry: ConfigEntry, subentry_id: str) -> dict[str, Any]:
    return dict(
        await hass.config_entries.subentries.async_init(
            (entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id}
        )
    )


async def _hint(hass: HomeAssistant, entry: ConfigEntry) -> str:
    [home] = entry.subentries
    return (await _menu(hass, entry, home))["description_placeholders"]["fees_hint"]


async def _save_components(hass: HomeAssistant, entry: ConfigEntry, *components: dict[str, Any]) -> str:
    """Save the page of the price components and return the hint of the menu that follows."""
    [home] = entry.subentries
    subentries = hass.config_entries.subentries
    result = await _menu(hass, entry, home)
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "price_components"})
    result = await subentries.async_configure(
        result["flow_id"], {"components": list(components), CONF_HOURLY_BILLING: False}
    )
    await hass.async_block_till_done()
    assert result["step_id"] == "reconfigure"
    return result["description_placeholders"]["fees_hint"]


async def test_the_setup_ends_with_the_question(hass: HomeAssistant) -> None:
    """With the three choices and the name of the home."""
    result = await _setup(hass, "DE-LU")

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "fees"
    assert result["menu_options"] == CHOICES
    assert result["description_placeholders"] == {"home": "Germany and Luxembourg", "note": ""}


async def test_entering_them_now(hass: HomeAssistant) -> None:
    """The form is that of the home's settings, prefilled for the country, checked, and without an example."""
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    assert result["step_id"] == "fees_components"
    assert set(result["description_placeholders"]) == {
        "home",
        "provider",
        "unit",
        "included",
        "note",
        "defaults",
        "subunit",
    }
    components, _ = result["data_schema"].schema
    filled = components.description["suggested_value"]
    assert list(dict.fromkeys(part["kind"] for part in filled)) == ["margin", "grid_fee", "energy_tax", "levy", "vat"]
    assert {part.get("value") for part in filled if part["kind"] == "energy_tax"} == {0.0205, 0.001}

    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"components": [{**GRID_FEE, "windows": ["late"]}], CONF_HOURLY_BILLING: False},
        )
    )
    assert result["errors"] == {"base": "invalid_window"}

    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"components": [GRID_FEE, VAT], CONF_HOURLY_BILLING: True}
        )
    )
    entry = await _created(hass, result)
    [options] = _options(entry)
    assert [(part["kind"], part["value"]) for part in options[CONF_PRICE_COMPONENTS]] == [
        ("grid_fee", 0.1),
        ("vat", 19),
    ]
    assert options[CONF_HOURLY_BILLING] is True
    assert CONF_FEES_ANSWER not in options
    assert await _hint(hass, entry) == ""


@pytest.mark.parametrize(
    ("choice", "answer", "hinted"),
    [pytest.param("fees_later", "later", True, id="later"), pytest.param("fees_bare", "bare", False, id="bare")],
)
async def test_the_answer_is_kept(hass: HomeAssistant, choice: str, answer: str, hinted: bool) -> None:
    """Later is reminded of, the bare price on purpose is not, and a reset keeps both."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), choice))

    [options] = _options(entry)
    assert options[CONF_FEES_ANSWER] == answer
    assert CONF_PRICE_COMPONENTS not in options
    assert bool(await _hint(hass, entry)) is hinted

    [home] = entry.subentries
    subentries = hass.config_entries.subentries
    result = await _menu(hass, entry, home)
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "reset_to_defaults"})
    await subentries.async_configure(result["flow_id"], {"confirm_reset": True})
    await hass.async_block_till_done()
    assert _options(entry)[0][CONF_FEES_ANSWER] == answer


async def test_the_hint_ends_once_an_amount_besides_vat_counts(hass: HomeAssistant) -> None:
    """Also for a home from before the question, which has no answer."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    [home] = entry.subentries.values()
    options = {key: value for key, value in home.data[CONF_OPTIONS].items() if key != CONF_FEES_ANSWER}
    hass.config_entries.async_update_subentry(entry, home, data={**home.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()
    assert "Price Components" in await _hint(hass, entry)

    assert await _save_components(hass, entry, VAT, {"kind": "grid_fee", "vat": True})
    assert await _save_components(hass, entry, VAT, GRID_FEE) == ""


async def test_official_amounts_do_not_hide_what_is_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Saving the list as it was filled leaves the grid fee open; with the switch, it means the bare price."""
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    components, _ = result["data_schema"].schema
    filled = components.description["suggested_value"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"components": filled, CONF_HOURLY_BILLING: False}
    )
    entry = await _created(hass, dict(result))

    hint = await _hint(hass, entry)
    assert "Supplier margin, Grid fee, Konzessionsabgabe." in hint
    assert "Stromsteuer" not in hint and "2027-12-31" not in hint
    freezer.move_to("2028-01-01T11:05:00+00:00")
    assert "- KWKG-Umlage, 2027-12-31: 0.00451 €/kWh" in await _hint(hass, entry)
    freezer.move_to("2026-12-29T11:05:00+00:00")

    [home] = entry.subentries.values()
    options = {key: value for key, value in home.data[CONF_OPTIONS].items() if key != CONF_PRICE_COMPONENTS}
    hass.config_entries.async_update_subentry(entry, home, data={**home.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()
    assert await _save_page(hass, entry, *filled, bare=True) == ""
    assert _options(entry)[0][CONF_PRICE_COMPONENTS] == []
    assert _options(entry)[0][CONF_FEES_ANSWER] == "bare"


async def test_an_amount_in_cents_is_noticed(hass: HomeAssistant) -> None:
    """The setup asks once and takes it the second time; the settings take it at once and name it."""
    cents = {"components": [{**GRID_FEE, "value": 8.15}, VAT], CONF_HOURLY_BILLING: False}
    flow = hass.config_entries.flow
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    result = await flow.async_configure(result["flow_id"], cents)
    assert result["errors"] == {"base": "high_amounts"}
    assert all("high_amounts" in texts for texts in _texts("config", "error"))
    assert all("high_amounts" in texts for texts in _texts("config_subentries", "home", "error"))
    entry = await _created(hass, dict(await flow.async_configure(result["flow_id"], cents)))
    assert "Grid fee (8.15 €/kWh)" in await _hint(hass, entry)

    assert await _save_components(hass, entry, {**GRID_FEE, "value": 0.0815}, VAT) == ""
    assert "Grid fee (20.5 €/kWh)" in await _save_components(hass, entry, {**GRID_FEE, "value": 20.5}, VAT)
    assert _options(entry)[0][CONF_PRICE_COMPONENTS][0]["value"] == 20.5


async def test_a_home_in_luxembourg_gets_the_amounts_of_luxembourg(hass: HomeAssistant) -> None:
    """It shares the price zone with Germany, and nothing else."""
    hass.config.country = "LU"
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    components, _ = result["data_schema"].schema
    filled = components.description["suggested_value"]

    assert [part["value"] for part in filled if part["kind"] in ("levy", "vat")] == [-0.0371, 8]


async def test_each_of_several_zones_is_asked_about(hass: HomeAssistant) -> None:
    """Zones can be in different countries, so each has its own question."""
    result = await _setup(hass, "DE-LU", "AT")
    homes = [result["description_placeholders"]["home"]]
    result = await _choose(hass, result, "fees_bare")
    assert result["step_id"] == "fees"
    homes.append(result["description_placeholders"]["home"])

    entry = await _created(hass, await _choose(hass, result, "fees_later"))

    assert homes == [subentry.title for subentry in entry.subentries.values()]
    assert [options[CONF_FEES_ANSWER] for options in _options(entry)] == ["bare", "later"]


async def test_a_home_added_later_is_asked_about(hass: HomeAssistant) -> None:
    """The same question, in the flow of the home."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})

    result = await subentries.async_configure(result["flow_id"], {"home_id": "AT"})
    assert result["step_id"] == "fees"
    assert result["menu_options"] == CHOICES
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "fees_components"})
    result = await subentries.async_configure(result["flow_id"], {"components": [GRID_FEE], CONF_HOURLY_BILLING: False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert _options(entry)[1][CONF_PRICE_COMPONENTS][0]["value"] == 0.1
    assert len(entry.subentries) == 2


def _texts(*path: str) -> list[dict[str, Any]]:
    """Return a part of the translations in every language."""
    result = []
    for file in sorted(TRANSLATIONS.glob("*.json")):
        texts = json.loads(file.read_text(encoding="utf-8"))
        for key in path:
            texts = texts.get(key, {})
        result.append(texts)
    return result


@pytest.mark.parametrize(("components", "error"), MISTAKES)
async def test_every_mistake_has_a_text_in_the_setup_and_in_the_flow_of_a_home(
    hass: HomeAssistant, components: list[dict[str, Any]], error: str
) -> None:
    """Each flow has its own texts."""
    entered = {"components": components, CONF_HOURLY_BILLING: False}
    flow = hass.config_entries.flow
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    result = await flow.async_configure(result["flow_id"], entered)
    assert result["errors"] == {"base": error}
    assert all(error in texts for texts in _texts("config", "error"))

    entry = await _created(hass, await _choose(hass, await _setup_again(hass, result), "fees_later"))
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    result = await subentries.async_configure(result["flow_id"], {"home_id": "AT"})
    result = await subentries.async_configure(result["flow_id"], {"next_step_id": "fees_components"})
    result = await subentries.async_configure(result["flow_id"], entered)
    assert result["errors"] == {"base": error}
    assert all(error in texts for texts in _texts("config_subentries", "home", "error"))


async def _setup_again(hass: HomeAssistant, result: dict[str, Any]) -> dict[str, Any]:
    """Give up a setup that was left open and start another one."""
    hass.config_entries.flow.async_abort(result["flow_id"])
    return await _setup(hass, "DE-LU")


async def _components_page(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    [home] = entry.subentries
    result = await _menu(hass, entry, home)
    return dict(
        await hass.config_entries.subentries.async_configure(result["flow_id"], {"next_step_id": "price_components"})
    )


async def _save_page(hass: HomeAssistant, entry: ConfigEntry, *components: dict[str, Any], bare: bool) -> str:
    """Save the page of the price components with its switch and return the hint of the menu that follows."""
    result = await _components_page(hass, entry)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"components": list(components), CONF_HOURLY_BILLING: False, "bare_price": bare}
    )
    await hass.async_block_till_done()
    return result["description_placeholders"]["fees_hint"]


def _switch(result: dict[str, Any]) -> bool:
    [key] = [key for key in result["data_schema"].schema if key == "bare_price"]
    return key.default()


async def test_the_answer_can_be_changed_on_the_page_of_the_components(hass: HomeAssistant) -> None:
    """The switch ends the hint on purpose; amounts clear it, and without them the hint is back."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    assert _switch(await _components_page(hass, entry)) is False

    assert await _save_page(hass, entry, bare=True) == ""
    assert _options(entry)[0][CONF_FEES_ANSWER] == "bare"
    assert _switch(await _components_page(hass, entry)) is True

    assert await _save_page(hass, entry, GRID_FEE, bare=True) == ""
    assert _options(entry)[0][CONF_FEES_ANSWER] == "later"
    assert _switch(await _components_page(hass, entry)) is False

    assert await _save_page(hass, entry, bare=False)


async def test_two_dialogs_for_one_zone_give_two_homes(hass: HomeAssistant) -> None:
    """What tells them apart is settled when a home is created, not before the question."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    subentries = hass.config_entries.subentries
    dialogs = []
    for _ in range(2):
        result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
        dialogs.append(await subentries.async_configure(result["flow_id"], {"home_id": "AT"}))

    for dialog in dialogs:
        result = await subentries.async_configure(dialog["flow_id"], {"next_step_id": "fees_later"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    added = [subentry for subentry in entry.subentries.values() if subentry.data["home_id"] == "AT"]
    assert [subentry.title for subentry in added] == ["Austria", "Austria 2"]
    assert len({subentry.unique_id for subentry in added}) == 2
