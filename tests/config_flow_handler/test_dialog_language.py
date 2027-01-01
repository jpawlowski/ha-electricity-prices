"""The texts a dialog puts together follow whoever sees it, and what it stores follows Home Assistant."""

from collections.abc import Iterator
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp.test_utils import make_mocked_request
import pytest
from pytest_homeassistant.common import MockUser
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.config_flow_handler.entity_check import (
    STEP_TO_SENSOR_KEYS,
    async_get_entity_names,
)
from custom_components.electricity_prices.config_flow_handler.language import find_dialog_language
from custom_components.electricity_prices.const import CONF_HOURLY_BILLING, DOMAIN
from custom_components.electricity_prices.utils.translations import async_load_translations, get_custom_translation
from homeassistant.components.frontend.storage import async_user_store
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import current_request
from tests.test_smard import serve_smard

# Home Assistant keeps the user of a request under a plain string
pytestmark = [pytest.mark.filterwarnings("ignore::aiohttp.web_exceptions.NotAppKeyWarning")]


@pytest.fixture
def browser(hass: HomeAssistant, request: pytest.FixtureRequest) -> Iterator[MockUser]:
    """Send everything from a browser with these languages, as a signed-in user."""
    user = MockUser().add_to_hass(hass)
    sent = make_mocked_request("POST", "/", headers={"Accept-Language": getattr(request, "param", "en-US,de-DE;q=0.9")})
    sent["hass_user"] = user
    token = current_request.set(sent)
    yield user
    current_request.reset(token)


async def _choose_in_profile(hass: HomeAssistant, user: MockUser, language: str) -> None:
    await (await async_user_store(hass, user.id)).async_set_item("language", {"language": language})


@pytest.mark.parametrize(
    ("browser", "expected"),
    [("de-DE,en;q=0.5", "de"), ("no", "nb"), ("*", "en"), ("", "en"), ("fr-FR", "en"), ("../../secrets", "en")],
    indirect=["browser"],
)
async def test_without_a_choice_in_the_profile_the_browser_decides(
    hass: HomeAssistant, browser: MockUser, expected: str
) -> None:
    await async_user_store(hass, browser.id)
    assert find_dialog_language(hass) == expected


@pytest.mark.parametrize("language", ["de", "en", "nb", "nl", "sv"])
async def test_every_price_zone_has_a_name_of_its_own(hass: HomeAssistant, language: str) -> None:
    await async_load_translations(hass, language)
    names = get_custom_translation(["zones"], language)
    assert set(names) == set(ZONES)
    assert len(set(names.values())) == len(ZONES)


async def test_a_warning_names_entities_as_home_assistant_does(hass: HomeAssistant) -> None:
    keys = [key for keys in STEP_TO_SENSOR_KEYS.values() for key in keys]
    names = await async_get_entity_names(hass, keys, "de")
    assert not set(names) & set(keys)
    assert "Bestpreis-Zeitraum" in names


@pytest.mark.freeze_time("2027-01-01T12:00:00+00:00")
async def test_the_price_components_in_the_language_of_the_profile(
    hass: HomeAssistant, browser: MockUser, aioclient_mock: AiohttpClientMocker
) -> None:
    """Also where Home Assistant and the browser have another one."""
    serve_smard(aioclient_mock, datetime(2026, 12, 23, tzinfo=ZoneInfo("Europe/Berlin")), [100.0] * (7 * 96))
    hass.config.country = "DE"
    await _choose_in_profile(hass, browser, "de")
    flow = hass.config_entries.flow
    result: dict[str, Any] = dict(await flow.async_init(DOMAIN, context={"source": SOURCE_USER}))
    for answer in (
        {"next_step_id": "exchange"},
        {"homes": ["DE-LU"]},
        {"service_1": "smard"},
        {"next_step_id": "fees_components"},
    ):
        if result["step_id"] == "zones":
            [zones] = result["data_schema"].schema.values()
            shown_zones = {option["value"]: option["label"] for option in zones.config["options"]}
            assert zones.config["sort"]
        result = dict(await flow.async_configure(result["flow_id"], answer))
    assert shown_zones["AT"] == "Österreich"
    assert shown_zones["DE-LU"] == "Deutschland und Luxemburg"

    texts = result["description_placeholders"]
    assert texts["provider"] == "Börsenpreise"
    assert texts["included"] == "nichts außer dem Börsenpreis"
    assert "amtlich, abgeglichen mit ihren Quellen am 01.01.2027" in texts["defaults"]
    assert "Abgelaufene Beträge" in texts["defaults"]
    fields, _ = result["data_schema"].schema
    shown = fields.description["suggested_value"]
    assert [part["name"] for part in shown][1:4] == [
        "✏️ Netzentgelt",
        "Stromsteuer (– 2026)",
        "Stromsteuer (2027)",
    ]
    kinds = result["data_schema"].schema[fields].config["fields"]["kind"]["selector"].config["options"]
    assert {"value": "grid_fee", "label": "Netzentgelt"} in kinds

    result = dict(await flow.async_configure(result["flow_id"], {"components": shown, CONF_HOURLY_BILLING: False}))
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.title == "Exchange prices"
    [home] = entry.subentries.values()
    assert home.title == "Germany and Luxembourg"
    stored = home.data["options"]["price_components"]
    assert stored[1] == {"kind": "grid_fee", "vat": True}
    assert not any("✏️" in part.get("name", "") for part in stored)
    await hass.config_entries.async_unload(entry.entry_id)
