"""Exchange prices with several services, from the setup to the entities, with the real services and flows."""

from collections.abc import AsyncIterator
import contextlib
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker, AiohttpClientMockResponse

from custom_components.electricity_prices.api import ElectricityPricesApiClientError, ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics
from custom_components.electricity_prices.utils.providers import zone_name
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .fees_question import answer_fees
from .test_entsoe import API as ENTSOE, TOKEN, document, series
from .test_nord_pool import API as NORD_POOL, serve
from .test_smard import ECB, serve_smard

BERLIN = ZoneInfo("Europe/Berlin")
FIRST_DAY = datetime(2026, 12, 23, tzinfo=BERLIN)
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
PRICE = "sensor.germany_and_luxembourg_current_electricity_price"
LIFECYCLE = "sensor.germany_and_luxembourg_data_lifecycle_status"
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"

pytestmark = [pytest.mark.integration, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


def _entsoe_week(price: float) -> str:
    """Return a week of prices of ENTSO-E, all the same."""
    return document(series({1: price}, start=FIRST_DAY, end=FIRST_DAY + timedelta(days=7)))


def _serve(aioclient_mock: AiohttpClientMocker, smard: float | None = 100.0) -> None:
    """Answer SMARD with a week of one price, or with an error, and ENTSO-E with 20 ct."""
    if smard is None:
        aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    else:
        serve_smard(aioclient_mock, FIRST_DAY, [smard] * (7 * 96))
    aioclient_mock.get(ENTSOE, text=_entsoe_week(200.0))


async def _step(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any]) -> dict[str, Any]:
    """Send what a form asked for."""
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], user_input))


async def _start(hass: HomeAssistant, *zones: str) -> dict[str, Any]:
    """Choose exchange prices and the price zones; the services come next."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _step(hass, result, {"next_step_id": "exchange"})
    assert result["step_id"] == "zones"
    return await _step(hass, result, {"homes": list(zones)})


async def _choose(hass: HomeAssistant, *services: str, zones: tuple[str, ...] = ("DE-LU",)) -> dict[str, Any]:
    """Choose exchange prices, the zones and then services in this order."""
    result = await _start(hass, *zones)
    return await _step(hass, result, {f"service_{index}": key for index, key in enumerate(services, 1)})


async def _create(hass: HomeAssistant, result: dict[str, Any]) -> ConfigEntry:
    """Return the entry the flow creates, with the fees put off."""
    result = await answer_fees(hass.config_entries.flow, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED
    return result["result"]


async def _reconfigure(hass: HomeAssistant, entry: ConfigEntry, *services: str) -> dict[str, Any]:
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    assert result["step_id"] == "reconfigure_exchange"
    selection = {f"service_{index}": key for index, key in enumerate(services, 1)}
    return dict(await flow.async_configure(result["flow_id"], selection))


def _registry(hass: HomeAssistant, entry: ConfigEntry) -> set[tuple[str, str]]:
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {(each.entity_id, each.unique_id) for each in entities}


def _options(result: dict[str, Any]) -> dict[str, str]:
    """Return the labels of the zones a form offers."""
    [selector] = result["data_schema"].schema.values()
    return {option["value"]: option["label"] for option in selector.config["options"]}


def _options_of_first(result: dict[str, Any]) -> list[str]:
    """Return the services the first field offers."""
    return next(iter(result["data_schema"].schema.values())).config["options"]


def _suggested(result: dict[str, Any]) -> list[Any]:
    """Return what each field of a form starts with."""
    return [(key.description or {}).get("suggested_value") for key in result["data_schema"].schema]


@pytest.fixture
async def entry(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> AsyncIterator[ConfigEntry]:
    """SMARD first, ENTSO-E behind it, one home in DE-LU."""
    _serve(aioclient_mock)
    hass.config.country = "DE"
    result = await _choose(hass, "smard", "entsoe")
    result = await _step(hass, result, {"security_token": TOKEN})
    created = await _create(hass, result)
    yield created
    await hass.config_entries.async_unload(created.entry_id)


async def test_setup_with_three_services(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Each asks for what it needs, in their order."""
    hass.config.country = "DE"

    result = await _choose(hass, "smard", "entsoe", "nord_pool")
    assert result["step_id"] == "service_entsoe"
    aioclient_mock.get(ENTSOE, status=401)
    result = await _step(hass, result, {"security_token": "wrong"})
    assert result["errors"] == {"base": "auth"}
    aioclient_mock.clear_requests()
    _serve(aioclient_mock)
    result = await _step(hass, result, {"security_token": TOKEN})
    assert result["step_id"] == "service_nord_pool"
    result = await _step(hass, result, {"confirm": False})
    assert result["errors"] == {"base": "not_confirmed"}
    result = await _step(hass, result, {"confirm": True})

    created = await _create(hass, result)
    assert created.data["services"] == ["smard", "entsoe", "nord_pool"]
    assert [home.data["home_id"] for home in created.subentries.values()] == ["DE-LU"], "the zone outlived the error"
    await hass.config_entries.async_unload(created.entry_id)


@pytest.mark.parametrize(
    ("country", "preselected"),
    [
        pytest.param("AT", ["AT"], id="one-zone-is-preselected"),
        pytest.param("NO", [], id="of-several-none"),
    ],
)
async def test_every_zone_is_listed_by_its_name_and_that_of_the_country_is_preselected(
    hass: HomeAssistant, country: str, preselected: list[str]
) -> None:
    """The frontend sorts by the name it shows, in the user's language."""
    hass.config.country = country
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await _step(hass, result, {"next_step_id": "exchange"})

    [selector] = result["data_schema"].schema.values()
    assert selector.config["sort"] is True
    assert len(_options(result)) == len(ZONES)
    assert _suggested(result) == [preselected]


@pytest.mark.parametrize(
    ("zones", "offered", "preselected"),
    [
        pytest.param(("DE-LU",), ["smard", "entsoe", "nord_pool"], ["smard"], id="smard"),
        pytest.param(("ES",), ["entsoe"], ["entsoe"], id="only-entsoe"),
        pytest.param(("FI",), ["entsoe", "nord_pool"], ["entsoe"], id="nord-pool-is-not-preselected"),
        pytest.param(("NO1", "NO2"), ["smard", "entsoe", "nord_pool"], ["smard", "entsoe"], id="two"),
        pytest.param(("ES", "PT"), ["entsoe"], ["entsoe"], id="two-of-one-service"),
    ],
)
async def test_the_services_of_the_zones(
    hass: HomeAssistant, zones: tuple[str, ...], offered: list[str], preselected: list[str]
) -> None:
    """Only those that have one of them, one field each, preselected to cover all without an account if possible."""
    result = await _start(hass, *zones)

    assert result["step_id"] == "exchange"
    assert len(result["data_schema"].schema) == len(offered)
    assert _options_of_first(result) == offered
    assert [value for value in _suggested(result) if value] == preselected


async def test_a_zone_no_chosen_service_has_is_named(hass: HomeAssistant) -> None:
    result = await _start(hass, "SE3", "SE4")

    result = await _step(hass, result, {"service_1": "smard"})
    assert result["errors"] == {"base": "zone_not_covered"}
    assert result["description_placeholders"]["homes"] == "Sweden South-Central (Stockholm)"


async def test_one_service_is_shown_as_what_it_is(hass: HomeAssistant) -> None:
    result = await _start(hass, "ES")

    said = result["description_placeholders"]
    assert said["note"] == "Only one service has your price zone."
    assert said["services"].startswith("- **ENTSO-E:**")


async def test_no_zone_is_an_error(hass: HomeAssistant) -> None:
    result = await _start(hass)

    assert result["step_id"] == "zones"
    assert result["errors"] == {"homes": "no_zone_selected"}


async def _add_home(hass: HomeAssistant, entry: ConfigEntry, zone: str) -> dict[str, Any]:
    """Add a home in a zone, and return what comes after the zone."""
    subentries = hass.config_entries.subentries
    result = await subentries.async_init((entry.entry_id, SUBENTRY_TYPE_HOME), context={"source": SOURCE_USER})
    assert _options(dict(result)) == {code: zone_name(code, "en") for code in ZONES}, "every zone, by its name alone"
    return dict(await subentries.async_configure(result["flow_id"], {"home_id": zone}))


async def test_add_home_in_a_zone_the_services_have_asks_for_none(hass: HomeAssistant, entry: ConfigEntry) -> None:
    result = await _add_home(hass, entry, "SE3")

    assert result["step_id"] == "fees"


async def test_add_home_in_another_zone_asks_for_a_service_that_has_it(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """It comes behind those the entry has, and nothing is stored before the home is."""
    _serve(aioclient_mock)
    hass.config.country = "DE"
    created = await _create(hass, await _choose(hass, "smard"))
    subentries = hass.config_entries.subentries

    result = await _add_home(hass, created, "FI")
    assert result["step_id"] == "exchange"
    assert _options_of_first(result) == ["entsoe", "nord_pool"]
    assert [value for value in _suggested(result) if value] == ["entsoe"]
    result = dict(await subentries.async_configure(result["flow_id"], {"service_1": "entsoe"}))
    assert result["step_id"] == "service_entsoe"
    result = dict(await subentries.async_configure(result["flow_id"], {"security_token": TOKEN}))
    if result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = dict(await subentries.async_configure(result["flow_id"]))
    assert created.data["services"] == ["smard"]
    result = await answer_fees(subentries, result)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert created.data["services"] == ["smard", "entsoe"]
    assert created.data["security_token"] == TOKEN
    assert created.data["account_id"] == "public"
    assert created.state is ConfigEntryState.LOADED
    assert [home.data["home_id"] for home in created.subentries.values()] == ["DE-LU", "FI"]
    assert set(created.runtime_data.homes) == set(created.subentries), "the home is set up with the new service"
    await hass.config_entries.async_unload(created.entry_id)


async def test_a_service_taken_out_while_a_home_is_added_is_asked_for_again(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    subentries = hass.config_entries.subentries
    result = await _add_home(hass, entry, "FI")
    assert result["step_id"] == "fees"
    await _reconfigure(hass, entry, "smard")
    await hass.async_block_till_done()

    result = await answer_fees(subentries, result)

    assert result["step_id"] == "exchange"
    result = dict(await subentries.async_configure(result["flow_id"], {"service_1": "nord_pool"}))
    result = dict(await subentries.async_configure(result["flow_id"], {"confirm": True}))
    assert (await answer_fees(subentries, result))["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.data["services"] == ["smard", "nord_pool"]


async def test_the_choice_is_stored_in_its_order(hass: HomeAssistant, entry: ConfigEntry) -> None:
    assert dict(entry.data) == {
        "provider": "exchange",
        "services": ["smard", "entsoe"],
        "security_token": TOKEN,
        "account_id": "public",
        "account_name": "",
    }
    assert entry.title == "Exchange prices"
    assert entry.unique_id == "exchange_public"


async def test_each_service_is_chosen_only_once(hass: HomeAssistant) -> None:
    result = await _choose(hass, "smard", "smard")

    assert result["step_id"] == "exchange"
    assert result["errors"] == {"base": "duplicate_service"}


async def test_the_services_that_were_used_are_named(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """In the attribution all chosen ones with their credits, today's also in the attribute and the diagnostics."""
    state = hass.states.get(PRICE)
    assert state is not None
    assert "SMARD.de (CC BY 4.0); ENTSO-E Transparency Platform" in state.attributes["attribution"]
    lifecycle = hass.states.get(LIFECYCLE)
    assert lifecycle is not None
    assert lifecycle.attributes["price_service"] == "SMARD"

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["services"] == ["smard", "entsoe"]
    [home] = diagnostics["homes"]
    assert home["delivered_by"]["2026-12-29"] == ["smard"]
    assert TOKEN not in str(diagnostics)


async def test_no_response_of_an_action_names_a_service(hass: HomeAssistant, entry: ConfigEntry) -> None:
    answer = await hass.services.async_call(
        DOMAIN,
        "get_price",
        {"start_time": TODAY, "end_time": TODAY + timedelta(hours=1)},
        blocking=True,
        return_response=True,
    )

    assert answer is not None
    assert answer["price_info"]
    assert "delivered_by" not in str(answer)


async def test_another_order_changes_no_entity(
    hass: HomeAssistant, entry: ConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Without the token the old one stays, and homes and entities are what they were."""
    before = _registry(hass, entry)
    homes = dict(entry.subentries)

    result = await _reconfigure(hass, entry, "entsoe", "smard")
    assert result["step_id"] == "reconfigure_entsoe"
    result = await _step(hass, result, {})
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert entry.data["services"] == ["entsoe", "smard"]
    assert entry.data["security_token"] == TOKEN
    assert entry.state is ConfigEntryState.LOADED
    assert _registry(hass, entry) == before
    assert dict(entry.subentries) == homes


async def test_a_service_that_is_taken_out_takes_its_token_along(hass: HomeAssistant, entry: ConfigEntry) -> None:
    result = await _reconfigure(hass, entry, "smard")
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    assert "security_token" not in entry.data


async def test_a_zone_in_use_keeps_a_service(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """SMARD has no SE3, so the home there cannot be left with it alone."""
    serve(aioclient_mock)
    hass.config.country = "SE"
    result = await _choose(hass, "nord_pool", zones=("SE3",))
    result = await _step(hass, result, {"confirm": True})
    created = await _create(hass, result)

    result = await _reconfigure(hass, created, "smard")

    assert result["errors"] == {"base": "zone_not_covered"}
    assert result["description_placeholders"]["homes"] == "Sweden South-Central (Stockholm)"
    assert created.data["services"] == ["nord_pool"]
    await hass.config_entries.async_unload(created.entry_id)


@pytest.mark.parametrize(
    ("nord_pool_works", "price"),
    [pytest.param(True, 0.1, id="nord-pool-in-kronor"), pytest.param(False, 1.2, id="entsoe-converted")],
)
async def test_sweden_in_kronor(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, nord_pool_works: bool, price: float
) -> None:
    """Nord Pool converts itself; the euro of ENTSO-E are converted with the rate of the European Central Bank."""
    if nord_pool_works:
        serve(aioclient_mock)
    else:
        aioclient_mock.get(NORD_POOL, status=500)
    aioclient_mock.get(ENTSOE, text=_entsoe_week(100.0))
    aioclient_mock.get(f"{ECB}/D.SEK.EUR.SP00.A", text="TIME_PERIOD,OBS_VALUE\n2026-12-18,12\n")
    hass.config.country = "SE"

    result = await _choose(hass, "nord_pool", "entsoe", zones=("SE3",))
    result = await _step(hass, result, {"confirm": True})
    assert result["step_id"] == "service_entsoe"
    result = await _step(hass, result, {"security_token": TOKEN})
    created = await _create(hass, result)

    state = hass.states.get("sensor.sweden_south_central_stockholm_current_electricity_price")
    assert state is not None
    assert float(state.state) == pytest.approx(price)
    await hass.config_entries.async_unload(created.entry_id)


async def test_a_rejected_token_is_asked_for_while_the_other_delivers(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, issue_registry: ir.IssueRegistry
) -> None:
    """A repair issue, no reauthentication; reconfiguring with a new token takes it back."""
    hass.config.country = "DE"
    asked: list[str] = []

    async def taken_once(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
        asked.append(method)
        if len(asked) == 1:
            return AiohttpClientMockResponse(method, url, text=_entsoe_week(200.0))
        return AiohttpClientMockResponse(method, url, status=401)

    aioclient_mock.get(ENTSOE, side_effect=taken_once)
    serve_smard(aioclient_mock, FIRST_DAY, [100.0] * (7 * 96))
    result = await _choose(hass, "entsoe", "smard")
    result = await _step(hass, result, {"security_token": TOKEN})

    created = await _create(hass, result)

    state = hass.states.get(PRICE)
    assert state is not None
    assert float(state.state) == 10.0
    issue = issue_registry.async_get_issue(DOMAIN, f"token_rejected_{created.entry_id}")
    assert issue is not None
    assert issue.translation_placeholders == {"service": "ENTSO-E"}
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)

    aioclient_mock.clear_requests()
    _serve(aioclient_mock)
    result = await _reconfigure(hass, created, "entsoe", "smard")
    result = await _step(hass, result, {"security_token": "new"})
    await hass.async_block_till_done()

    assert created.data["security_token"] == "new"
    assert issue_registry.async_get_issue(DOMAIN, f"token_rejected_{created.entry_id}") is None
    await hass.config_entries.async_unload(created.entry_id)


async def test_a_rejected_token_alone_starts_reauthentication(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(ENTSOE, status=401)
    created = MockConfigEntry(
        domain=DOMAIN,
        unique_id="exchange_public",
        data={
            "provider": "exchange",
            "services": ["entsoe"],
            "security_token": "old",
            "account_id": "public",
            "account_name": "",
        },
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_HOME,
                "title": "Home",
                "unique_id": "DE-LU",
                "data": {
                    "home_id": "DE-LU",
                    "home": {"id": "DE-LU", "timezone": "Europe/Berlin", "currency": "EUR", "details": {}},
                    "options": {},
                },
            }
        ],
    )
    created.add_to_hass(hass)

    await hass.config_entries.async_setup(created.entry_id)
    await hass.async_block_till_done()

    [flow] = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert flow["step_id"] == "reauth_entsoe"


@pytest.mark.parametrize("source", ["smard", "entsoe", "nord_pool"])
async def test_an_entry_of_a_former_source_says_what_to_do(hass: HomeAssistant, source: str) -> None:
    """Home Assistant starts, the entry fails with a reason, and its pages end with one."""
    created = MockConfigEntry(
        domain=DOMAIN,
        title="Old",
        unique_id=f"{source}_public",
        data={"provider": source, "account_id": "public", "account_name": ""},
    )
    created.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(created.entry_id)

    assert created.state is ConfigEntryState.SETUP_ERROR
    assert created.reason is not None
    assert "no longer has" in created.reason
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": created.entry_id}
    )
    assert result["reason"] == "source_gone"


def _missing_placeholders(result: dict[str, Any]) -> set[str]:
    """Return what the texts of a form refer to and do not get."""
    texts = json.loads((TRANSLATIONS / "en.json").read_text())["config"]
    step = texts["step"][result["step_id"]]
    shown = [step.get("title", ""), step["description"], *(texts["error"][key] for key in result["errors"].values())]
    wanted = {name for text in shown for name in re.findall(r"{(\w+)}", text)}
    return wanted - set(result["description_placeholders"] or {})


FAILURES = [
    pytest.param({"status": 401}, "auth", id="rejected"),
    pytest.param({"status": 429}, "rate_limited", id="rate-limit"),
    pytest.param({"exc": TimeoutError()}, "connection", id="unreachable"),
    pytest.param({"status": 500}, "service_error", id="server-error"),
    pytest.param({"exc": RuntimeError()}, "unknown", id="unknown"),
]


@pytest.mark.parametrize(("reply", "error"), FAILURES)
async def test_every_error_of_a_token_gets_its_placeholders(
    hass: HomeAssistant,
    entry: ConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    reply: dict[str, Any],
    error: str,
) -> None:
    """When reconfiguring and reauthenticating; the setup is the next test."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(ENTSOE, **reply)

    result = await _reconfigure(hass, entry, "smard", "entsoe")
    result = await _step(hass, result, {"security_token": "other"})
    assert result["errors"] == {"base": error}
    assert not _missing_placeholders(result)

    context = {"source": SOURCE_REAUTH, "entry_id": entry.entry_id}
    result = dict(await hass.config_entries.flow.async_init(DOMAIN, context=context, data=dict(entry.data)))
    result = await _step(hass, result, {"security_token": "other"})
    assert result["errors"] == {"base": error}
    assert not _missing_placeholders(result)


@pytest.mark.parametrize(("reply", "error"), FAILURES)
async def test_every_error_of_the_setup_gets_its_placeholders(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, reply: dict[str, Any], error: str
) -> None:
    aioclient_mock.get(ENTSOE, **reply)

    result = await _choose(hass, "entsoe", "nord_pool")
    result = await _step(hass, result, {"security_token": "other"})

    assert result["errors"] == {"base": error}
    assert not _missing_placeholders(result)


async def test_every_other_error_gets_its_placeholders(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    result = await _choose(hass, "nord_pool", "nord_pool", zones=("SE3",))
    assert result["errors"] == {"base": "duplicate_service"}
    assert not _missing_placeholders(result)

    result = await _step(hass, result, {"service_1": "nord_pool"})
    result = await _step(hass, result, {"confirm": False})
    assert result["errors"] == {"base": "not_confirmed"}
    assert not _missing_placeholders(result)

    serve(aioclient_mock)
    result = await _step(hass, result, {"confirm": True})
    created = await _create(hass, result)
    result = await _reconfigure(hass, created, "smard")
    assert result["errors"] == {"base": "zone_not_covered"}
    assert not _missing_placeholders(result)
    await hass.config_entries.async_unload(created.entry_id)


def _response(hass: HomeAssistant, first_day: int) -> Any:
    """Call get_price from a day of June up to the end of today."""
    return hass.services.async_call(
        DOMAIN,
        "get_price",
        {"start_time": TODAY.replace(day=first_day), "end_time": TODAY + timedelta(days=1)},
        blocking=True,
        return_response=True,
    )


@pytest.mark.parametrize(
    "since",
    [pytest.param(24, id="lacks-the-oldest-history-day"), pytest.param(28, id="lacks-a-day-the-sensors-show")],
)
async def test_nothing_delivered_is_lost_with_a_day_missing(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, since: int
) -> None:
    """SMARD is down and ENTSO-E lacks the older days: the sensors work, and an action learns what is missing."""
    hass.config.country = "DE"
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    prices = series({1: 200.0}, start=TODAY.replace(day=since), end=TODAY + timedelta(days=1))
    aioclient_mock.get(ENTSOE, text=document(prices))
    result = await _choose(hass, "smard", "entsoe")
    result = await _step(hass, result, {"security_token": TOKEN})
    created = await _create(hass, result)

    state = hass.states.get(PRICE)
    assert state is not None
    assert float(state.state) == 20.0
    answer = await _response(hass, since)
    assert answer["success"] is True, "what was delivered is in the cache"
    assert answer["interval_count"] == (30 - since) * 96
    answer = await _response(hass, 23)
    assert answer["success"] is False
    assert answer["reason"] == "price_data_unavailable"
    level = hass.states.get("sensor.germany_and_luxembourg_current_price_level")
    assert level is not None
    assert level.state == ("normal" if since == 24 else "unknown")
    await hass.config_entries.async_unload(created.entry_id)


def _serve_with_a_hole(aioclient_mock: AiohttpClientMocker, end: datetime) -> None:
    """SMARD is down, and ENTSO-E lacks the day before yesterday."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(re.compile(r"https://www\.smard\.de/"), status=500)
    older = series({1: 200.0}, start=FIRST_DAY, end=TODAY.replace(day=27))
    newer = series({1: 200.0}, start=TODAY.replace(day=28), end=end)
    aioclient_mock.get(ENTSOE, text=document(older, newer))


@pytest.mark.parametrize("arrives", [True, False], ids=["tomorrow-arrives", "tomorrow-is-overdue"])
async def test_an_older_day_nobody_has_is_no_outage(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
    arrives: bool,
) -> None:
    """Only a missing today, or a tomorrow that is due, counts; what comes in counts as a fetch."""
    hass.config.country = "DE"
    today_only = TODAY + timedelta(days=1)
    _serve_with_a_hole(aioclient_mock, today_only)
    result = await _choose(hass, "smard", "entsoe")
    result = await _step(hass, result, {"security_token": TOKEN})
    created = await _create(hass, result)
    events: list[Event] = []
    hass.bus.async_listen(f"{DOMAIN}_data_updated", events.append)
    [home] = created.runtime_data.homes.values()
    _serve_with_a_hole(aioclient_mock, today_only + timedelta(days=1) if arrives else today_only)

    # From 12:05 to 17:05 in Berlin
    for _ in range(20):
        freezer.tick(timedelta(minutes=15))
        await home.coordinator.async_refresh()
        await hass.async_block_till_done()

    issue = issue_registry.async_get_issue(DOMAIN, f"api_outage_{created.entry_id}_{home.subentry_id}")
    assert (issue is None) is arrives
    assert bool(events) is arrives
    assert home.coordinator.interval_pool.last_fetch_degraded is not arrives
    assert not arrives or home.coordinator.lifecycle.api_calls_today > 0
    await hass.config_entries.async_unload(created.entry_id)


@pytest.mark.parametrize(
    ("country", "offered", "preselected"),
    [
        pytest.param("SE", ["smard", "entsoe", "nord_pool"], ["smard", "entsoe"], id="some-zones-need-another"),
        pytest.param("FI", ["entsoe", "nord_pool"], ["entsoe"], id="no-zone-at-smard"),
        pytest.param("DE", ["smard", "entsoe", "nord_pool"], ["smard"], id="smard-has-it"),
        pytest.param("US", ["smard", "entsoe", "nord_pool"], ["smard"], id="country-without-zone"),
    ],
)
async def test_without_a_zone_the_country_decides(
    hass: HomeAssistant, entry_elsewhere: None, country: str, offered: list[str], preselected: list[str]
) -> None:
    """As when a home is about to move here: its country has to be served."""
    hass.config.country = country

    result = await _start(hass)

    assert [value for value in _suggested(result) if value] == preselected
    assert _options_of_first(result) == offered


@pytest.mark.parametrize(("home_country", "preselected"), [("NO", ["smard", "entsoe"]), ("DE", ["smard"])])
async def test_a_home_elsewhere_counts_as_well(hass: HomeAssistant, home_country: str, preselected: list[str]) -> None:
    """A Tibber home in Norway is not left without its zone because Home Assistant is set to Germany."""
    _tibber_entry(hass, home_country)
    hass.config.country = "DE"

    result = await _start(hass)

    assert [value for value in _suggested(result) if value] == preselected


@pytest.fixture
def entry_elsewhere(hass: HomeAssistant) -> None:
    """A home at another source, without a country of its own, so that moving it is possible."""
    _tibber_entry(hass, None)


def _tibber_entry(hass: HomeAssistant, country: str | None) -> None:
    home = {"id": "home", "timezone": "Europe/Oslo", "country": country, "details": {}}
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="tibber_x",
        data={"provider": "tibber", "access_token": "x", "account_id": "x", "account_name": ""},
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_HOME,
                "title": "Home",
                "unique_id": "home",
                "data": {"home_id": "home", "home": home, "options": {}},
            }
        ],
    ).add_to_hass(hass)


async def test_a_note_about_one_service_counts_the_zones(hass: HomeAssistant) -> None:
    result = await _start(hass, "ES", "PT")

    assert result["description_placeholders"]["note"] == "Only one service has your price zones."


@pytest.mark.parametrize("step", ["setup", "reauth"])
async def test_an_empty_token_is_an_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, step: str) -> None:
    aioclient_mock.get(ENTSOE, status=401)
    if step == "setup":
        result = await _choose(hass, "entsoe", zones=("ES",))
    else:
        created = MockConfigEntry(
            domain=DOMAIN,
            unique_id="exchange_public",
            data={
                "provider": "exchange",
                "services": ["entsoe"],
                "security_token": "old",
                "account_id": "public",
                "account_name": "",
            },
        )
        created.add_to_hass(hass)
        context = {"source": SOURCE_REAUTH, "entry_id": created.entry_id}
        result = dict(await hass.config_entries.flow.async_init(DOMAIN, context=context, data=dict(created.data)))

    result = await _step(hass, result, {"security_token": ""})

    assert result["errors"] == {"base": "auth"}
    assert aioclient_mock.call_count == 0


@pytest.mark.unit
@pytest.mark.parametrize(
    ("hour", "published", "asked"),
    [
        pytest.param(12, 96, False, id="tomorrow-not-published"),
        pytest.param(15, 96, True, id="tomorrow-overdue"),
        pytest.param(12, 97, True, id="tomorrow-partly-there"),
        pytest.param(12, 95, True, id="today-lacks-its-end"),
        pytest.param(15, 192, False, id="both-complete"),
    ],
)
async def test_which_missing_quarter_hours_of_smard_the_next_service_is_asked_for(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    hour: int,
    published: int,
    asked: bool,
) -> None:
    now = TODAY + timedelta(hours=hour)
    serve_smard(aioclient_mock, TODAY, [10.0] * published)
    aioclient_mock.get(ENTSOE, status=500)
    source = ElectricityPricesExchangeProvider(
        {"services": ["smard", "entsoe"], "security_token": TOKEN},
        session=async_get_clientsession(hass),
        user_agent="Test/1.0",
        now=lambda: now,
    )

    with contextlib.suppress(ElectricityPricesApiClientError):
        await source.async_get_prices(ZONES["DE-LU"].as_home(), TODAY, TODAY + timedelta(days=2))

    assert ("web-api.tp.entsoe.eu" in [call[1].host for call in aioclient_mock.mock_calls]) is asked


@pytest.mark.parametrize(
    ("zone", "named"),
    [pytest.param("DE-LU", True, id="with-smard"), pytest.param("FI", False, id="without-smard")],
)
async def test_the_setup_says_that_a_second_service_stands_in_for_smard(
    hass: HomeAssistant, zone: str, named: bool
) -> None:
    result = await _start(hass, zone)

    assert ("when SMARD fails" in result["description_placeholders"]["note"]) is named
