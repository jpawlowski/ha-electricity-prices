"""The question for fees and taxes at the end of a setup with exchange prices, and the hint while they are missing."""

from collections.abc import Iterator
from datetime import datetime
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.const import (
    CONF_AUTOMATIC_TAXES,
    CONF_FEES_ANSWER,
    CONF_GRID_COMPONENTS,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_SUPPLIER_COMPONENTS,
    CONF_TAX_COMPONENTS,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.logic.price import templates
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .test_smard import serve_smard

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

CHOICES = ["fees_components", "fees_later", "fees_bare", "fees_bare_with_vat"]
PRICE = "sensor.germany_and_luxembourg_current_electricity_price"
MARGIN = {"kind": "margin", "value": 0.02, "vat": True}
GRID_FEE = {"kind": "grid_fee", "value": 0.1, "vat": True}
VAT = {"kind": "vat", "value": 19}
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"
MISTAKES = [
    pytest.param([{**GRID_FEE, "windows": ["late"]}], "invalid_window", id="window"),
    pytest.param([{**GRID_FEE, "valid_from": "2027-02-01", "valid_to": "2027-01-01"}], "invalid_validity", id="days"),
    pytest.param([{"kind": "support", "value": 90}], "missing_threshold", id="threshold"),
    pytest.param([{**GRID_FEE, "months": ["1"]}] * 2, "overlapping_components", id="overlap"),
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


async def _open(hass: HomeAssistant, entry: ConfigEntry, *pages: str) -> dict[str, Any]:
    """Open a page of the price components, by way of the menus before it."""
    [home] = entry.subentries
    result = await _menu(hass, entry, home)
    for choice in ("price_components", *pages):
        assert choice in result["menu_options"]
        result = await _answer(hass, result, {"next_step_id": choice})
    return result


async def _answer(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    result = dict(await hass.config_entries.subentries.async_configure(result["flow_id"], user_input))
    await hass.async_block_till_done()
    return result


async def _save_grid(hass: HomeAssistant, entry: ConfigEntry, *components: dict[str, Any]) -> str:
    """Save the list for the grid and return the notes of the menu that follows."""
    result = await _open(hass, entry, "grid_components")
    result = await _answer(hass, result, {CONF_GRID_COMPONENTS: list(components)})
    assert result["step_id"] == "price_components"
    return result["description_placeholders"]["notes"]


def _shown(result: dict[str, Any], field: str) -> list[dict[str, Any]]:
    [key] = [key for key in result["data_schema"].schema if key == field]
    return key.description["suggested_value"]


def _price(hass: HomeAssistant) -> float:
    state = hass.states.get(PRICE)
    assert state is not None
    return float(state.state)


async def test_the_setup_ends_with_the_question(hass: HomeAssistant) -> None:
    """With the choices and the name of the home."""
    result = await _setup(hass, "DE-LU")

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "fees"
    assert result["menu_options"] == CHOICES
    assert result["description_placeholders"] == {"home": "Germany and Luxembourg", "note": ""}


async def test_entering_them_now(hass: HomeAssistant) -> None:
    """The form asks for the supplier and the grid, is checked, and says which taxes count by themselves."""
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    assert result["step_id"] == "fees_components"
    assert set(result["description_placeholders"]) == {"home", "note", "entering", "taxes"}
    assert (
        "- KWKG-Umlage: 0.00446 €/kWh until 2026-12-31, then 0.00451 €/kWh"
        in result["description_placeholders"]["taxes"]
    )
    assert set(result["data_schema"].schema) == {CONF_SUPPLIER_COMPONENTS, CONF_GRID_COMPONENTS, CONF_HOURLY_BILLING}

    flow = hass.config_entries.flow
    entered = {CONF_SUPPLIER_COMPONENTS: [MARGIN], CONF_GRID_COMPONENTS: [GRID_FEE], CONF_HOURLY_BILLING: True}
    entry = await _created(hass, dict(await flow.async_configure(result["flow_id"], entered)))
    [options] = _options(entry)
    assert {key: options[key] for key in entered} == entered
    assert options[CONF_AUTOMATIC_TAXES] is True
    assert CONF_TAX_COMPONENTS not in options
    assert CONF_FEES_ANSWER not in options
    assert await _hint(hass, entry) == ""
    # 10 ct at the exchange, 2 ct and 10 ct entered, 4.996 ct of taxes and levies, VAT
    assert _price(hass) == pytest.approx((10 + 2 + 10 + 4.996) * 1.19, abs=0.01)


@pytest.fixture
def austria_unknown(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Forget the official amounts of Austria."""
    cached = (templates.get_official_components, templates.get_official_vat)
    for function in cached:
        function.cache_clear()
    monkeypatch.delitem(templates.MARKETS, "AT")
    yield
    for function in cached:
        function.cache_clear()


@pytest.mark.usefixtures("austria_unknown")
async def test_without_official_amounts_the_taxes_are_a_list(hass: HomeAssistant) -> None:
    """Where nobody has looked up a country, there is nothing to switch on, neither in the setup nor later."""
    result = await _choose(hass, await _setup(hass, "DE-LU", "AT"), "fees_later")
    assert result["menu_options"] == CHOICES[:3]
    result = await _choose(hass, result, "fees_components")
    assert [entry["kind"] for entry in _shown(result, CONF_TAX_COMPONENTS)] == ["energy_tax", "levy", "vat"]
    assert "no official taxes" in result["description_placeholders"]["taxes"]
    entered = {CONF_TAX_COMPONENTS: [VAT], CONF_GRID_COMPONENTS: [GRID_FEE], CONF_HOURLY_BILLING: False}
    entry = await _created(hass, dict(await hass.config_entries.flow.async_configure(result["flow_id"], entered)))
    assert [options[CONF_AUTOMATIC_TAXES] for options in _options(entry)] == [True, False]

    home = list(entry.subentries)[1]
    result = await _menu(hass, entry, home)
    for choice in ("price_components", "tax_components"):
        result = await _answer(hass, result, {"next_step_id": choice})
    assert set(result["data_schema"].schema) == {CONF_TAX_COMPONENTS}


@pytest.mark.parametrize(
    ("choice", "answer", "hinted", "price"),
    [
        pytest.param("fees_later", "later", True, 14.996 * 1.19, id="later"),
        pytest.param("fees_bare", "bare", False, 10, id="bare"),
        pytest.param("fees_bare_with_vat", "bare_with_vat", False, 11.9, id="bare-with-vat"),
    ],
)
async def test_the_answer_is_kept(hass: HomeAssistant, choice: str, answer: str, hinted: bool, price: float) -> None:
    """Later is reminded of and has the taxes already, the bare price on purpose is not, and a reset keeps both."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), choice))

    for reset in (False, True):
        if reset:
            [home] = entry.subentries
            result = await _answer(hass, await _menu(hass, entry, home), {"next_step_id": "reset_to_defaults"})
            await _answer(hass, result, {"confirm_reset": True})
        [options] = _options(entry)
        assert options[CONF_FEES_ANSWER] == answer
        assert options[CONF_AUTOMATIC_TAXES] is True
        assert CONF_SUPPLIER_COMPONENTS not in options
        assert bool(await _hint(hass, entry)) is hinted
        assert _price(hass) == pytest.approx(price, abs=0.01)


async def test_the_hint_names_what_is_missing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """First that nothing is there, then each entry without an amount, and official amounts that have ended."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    assert "No amount of your supplier or your grid operator" in await _hint(hass, entry)

    assert "Supplier margin, Konzessionsabgabe." in await _save_grid(
        hass, entry, GRID_FEE, {"kind": "levy", "name": "Konzessionsabgabe"}
    )
    result = await _open(hass, entry, "supplier_components")
    result = await _answer(hass, result, {CONF_SUPPLIER_COMPONENTS: [MARGIN], CONF_HOURLY_BILLING: False})
    assert await _save_grid(hass, entry, GRID_FEE) == ""

    freezer.move_to("2028-01-01T11:05:00+00:00")
    hint = await _hint(hass, entry)
    assert "- KWKG-Umlage, 2027-12-31: 0.00451 €/kWh" in hint
    assert "Update the integration" in hint


async def test_taxes_change_hands_without_changing_the_price(hass: HomeAssistant) -> None:
    """Turned off, the list has the official amounts and is saved only once it was seen; turned on, it is gone."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    before = _price(hass)
    result = await _open(hass, entry, "tax_components")
    assert set(result["data_schema"].schema) == {CONF_AUTOMATIC_TAXES}
    assert (
        "- Stromsteuer: 0.0205 €/kWh until 2026-12-31, then 0.001 €/kWh" in result["description_placeholders"]["taxes"]
    )

    result = await _answer(hass, result, {CONF_AUTOMATIC_TAXES: False})
    filled = _shown(result, CONF_TAX_COMPONENTS)
    assert {part["value"] for part in filled if part["kind"] == "energy_tax"} == {0.0205, 0.001}
    assert _options(entry)[0][CONF_AUTOMATIC_TAXES] is True
    await _answer(hass, result, {CONF_AUTOMATIC_TAXES: False, CONF_TAX_COMPONENTS: filled})
    assert _options(entry)[0][CONF_AUTOMATIC_TAXES] is False
    assert _price(hass) == before

    result = await _open(hass, entry, "tax_components")
    await _answer(hass, result, {CONF_AUTOMATIC_TAXES: False})
    assert _options(entry)[0][CONF_TAX_COMPONENTS] == [], "a list that comes back empty was emptied"
    assert _price(hass) == 10

    result = await _open(hass, entry, "tax_components")
    await _answer(hass, result, {CONF_AUTOMATIC_TAXES: True})
    assert CONF_TAX_COMPONENTS not in _options(entry)[0]
    assert _price(hass) == before


async def test_another_supplier_from_a_day_on(hass: HomeAssistant) -> None:
    """What counts that day ends the day before; what starts later is named and stays."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    result = await _open(hass, entry, "supplier_components")
    later = {**MARGIN, "value": 0.05, "valid_from": "2027-07-01"}
    now = {**MARGIN, "valid_to": "2027-06-30"}
    await _answer(hass, result, {CONF_SUPPLIER_COMPONENTS: [now, later], CONF_HOURLY_BILLING: False})

    result = await _open(hass, entry, "price_changes", "supplier_change")
    result = await _answer(hass, result, {"first_day": "2027-02-01"})
    assert result["step_id"] == "change_values"
    assert result["description_placeholders"]["day"] == "2027-02-01"
    assert "Supplier margin, 2027-07-01 –" in result["description_placeholders"]["later"]
    first, second = _shown(result, CONF_SUPPLIER_COMPONENTS)
    wrong = await _answer(
        hass, result, {CONF_SUPPLIER_COMPONENTS: [{**first, "value": 0.03, "valid_to": "2027-01-15"}]}
    )
    assert wrong["errors"] == {"base": "invalid_validity"}
    result = await _answer(hass, result, {CONF_SUPPLIER_COMPONENTS: [{**first, "value": 0.03}, second]})

    assert result["step_id"] == "price_components"
    assert _options(entry)[0][CONF_SUPPLIER_COMPONENTS] == [
        {**MARGIN, "valid_to": "2027-01-31"},
        {**MARGIN, "value": 0.03, "valid_from": "2027-02-01", "valid_to": "2027-06-30"},
        later,
    ]


async def test_the_bare_price_keeps_the_lists(hass: HomeAssistant) -> None:
    """It is chosen on a page of its own, and the way back brings the entries back."""
    entry = await _created(hass, await _choose(hass, await _setup(hass, "DE-LU"), "fees_later"))
    await _save_grid(hass, entry, GRID_FEE)
    before = _price(hass)
    for answer, price in (("bare", 10), ("bare_with_vat", 11.9), ("later", before)):
        result = await _open(hass, entry, "price_changes", "bare_price")
        result = await _answer(hass, result, {CONF_FEES_ANSWER: answer})
        assert _price(hass) == pytest.approx(price, abs=0.01), answer
        assert ("Only the exchange price" in result["description_placeholders"]["notes"]) is (answer != "later")
        assert _options(entry)[0][CONF_GRID_COMPONENTS] == [GRID_FEE]


async def test_an_amount_in_cents_is_noticed(hass: HomeAssistant) -> None:
    """The setup asks once and takes it the second time; the settings take it at once and name it."""
    cents = {CONF_GRID_COMPONENTS: [{**GRID_FEE, "value": 8.15}], CONF_HOURLY_BILLING: False}
    flow = hass.config_entries.flow
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    result = await flow.async_configure(result["flow_id"], cents)
    assert result["errors"] == {"base": "high_amounts"}
    assert all("high_amounts" in texts for texts in _texts("config", "error"))
    assert all("high_amounts" in texts for texts in _texts("config_subentries", "home", "error"))
    entry = await _created(hass, dict(await flow.async_configure(result["flow_id"], cents)))
    assert "Grid fee (8.15 €/kWh)" in await _hint(hass, entry)

    assert await _save_grid(hass, entry, {**GRID_FEE, "value": 0.0815}) == ""
    assert "Grid fee (20.5 €/kWh)" in await _save_grid(hass, entry, {**GRID_FEE, "value": 20.5})
    assert _options(entry)[0][CONF_GRID_COMPONENTS][0]["value"] == 20.5


async def test_a_home_in_luxembourg_gets_the_amounts_of_luxembourg(hass: HomeAssistant) -> None:
    """It shares the price zone with Germany, and nothing else."""
    hass.config.country = "LU"
    result = await _choose(hass, await _setup(hass, "DE-LU"), "fees_components")
    taxes = result["description_placeholders"]["taxes"]
    assert "- Mécanisme de compensation: -0.0371 €/kWh" in taxes
    assert "- VAT: 8 %" in taxes

    entry = await _created(hass, await _choose(hass, await _setup_again(hass, result), "fees_later"))
    assert _price(hass) == pytest.approx((10 + 0.1 - 3.71) * 1.08, abs=0.01)
    assert entry.subentries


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
    result = await subentries.async_configure(
        result["flow_id"], {CONF_GRID_COMPONENTS: [GRID_FEE], CONF_HOURLY_BILLING: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert _options(entry)[1][CONF_GRID_COMPONENTS][0]["value"] == 0.1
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
    entered = {CONF_GRID_COMPONENTS: components, CONF_HOURLY_BILLING: False}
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
