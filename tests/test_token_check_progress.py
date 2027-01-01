"""ENTSO-E answers slowly, so the check of a token shows progress, and nobody behind it waits too long for it."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_capture_events
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api.exchange.provider import ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import EVENT_DATA_ENTRY_FLOW_PROGRESSED, FlowResultType

from .test_entsoe import TOKEN, document, series
from .test_exchange_setup import FIRST_DAY, _choose, _serve

pytestmark = [pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]

CHECK = "custom_components.electricity_prices.config_flow_handler.exchange_flow.async_check_service"
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"


class SlowCheck:
    """A check that answers when the test says so."""

    def __init__(self) -> None:
        self.answer: asyncio.Future[str | None] | None = None
        self.cancelled = False

    async def __call__(self, *_: Any) -> str | None:
        self.answer = asyncio.get_running_loop().create_future()
        try:
            return await self.answer
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.fixture
def check() -> Iterator[SlowCheck]:
    slow = SlowCheck()
    with patch(CHECK, slow):
        yield slow


@pytest.fixture(autouse=True)
def exchange_prices(aioclient_mock: AiohttpClientMocker) -> None:
    _serve(aioclient_mock)


async def _send(hass: HomeAssistant, result: dict[str, Any], user_input: dict[str, Any] | None) -> dict[str, Any]:
    return dict(await hass.config_entries.flow.async_configure(result["flow_id"], user_input))


async def _answer(hass: HomeAssistant, result: dict[str, Any], check: SlowCheck, error: str | None) -> dict[str, Any]:
    """Answer the check and return what the dialog shows after the progress step, which it asks for once it is told."""
    told = async_capture_events(hass, EVENT_DATA_ENTRY_FLOW_PROGRESSED)
    assert check.answer is not None
    check.answer.set_result(error)
    await hass.async_block_till_done()
    assert [event.data["flow_id"] for event in told] == [result["flow_id"]]
    return await _send(hass, result, None)


def _assert_progress(result: dict[str, Any], step: str) -> None:
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["step_id"] == f"check_{step}"
    assert result["progress_action"] == "check_token"
    assert result["description_placeholders"]["provider"] == "ENTSO-E"


async def test_the_setup_shows_progress_and_returns_to_the_form_on_an_error(
    hass: HomeAssistant, check: SlowCheck
) -> None:
    hass.config.country = "DE"
    result = await _choose(hass, "smard", "entsoe")

    result = await _send(hass, result, {"security_token": "wrong"})
    _assert_progress(result, "service_entsoe")
    result = await _answer(hass, result, check, "auth")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "service_entsoe"
    assert result["errors"] == {"base": "auth"}

    result = await _send(hass, result, {"security_token": TOKEN})
    _assert_progress(result, "service_entsoe")
    result = await _answer(hass, result, check, None)
    # On to the question for fees and taxes
    assert result["step_id"] == "fees"
    result = await _send(hass, result, {"next_step_id": "fees_later"})
    await hass.async_block_till_done()
    assert result["result"].data["services"] == ["smard", "entsoe"]
    assert result["result"].data["security_token"] == TOKEN
    await hass.config_entries.async_unload(result["result"].entry_id)


async def test_closing_the_dialog_ends_the_check(hass: HomeAssistant, check: SlowCheck) -> None:
    result = await _choose(hass, "entsoe", zones=("ES",))
    result = await _send(hass, result, {"security_token": TOKEN})

    hass.config_entries.flow.async_abort(result["flow_id"])
    await hass.async_block_till_done()

    assert check.cancelled
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.fixture
async def entry(hass: HomeAssistant) -> AsyncIterator[MockConfigEntry]:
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
    yield created
    await hass.async_block_till_done()


@pytest.mark.parametrize("source", [SOURCE_REAUTH, SOURCE_RECONFIGURE])
async def test_a_new_token_shows_progress(
    hass: HomeAssistant, check: SlowCheck, entry: MockConfigEntry, source: str
) -> None:
    flow = hass.config_entries.flow
    result = await flow.async_init(
        DOMAIN, context={"source": source, "entry_id": entry.entry_id}, data=dict(entry.data)
    )
    step = "reauth_entsoe"
    if source == SOURCE_RECONFIGURE:
        step = "reconfigure_entsoe"
        result = await _send(hass, result, {"service_1": "entsoe"})

    result = await _send(hass, result, {"security_token": "new"})
    _assert_progress(result, step)
    result = await _answer(hass, result, check, "service_error")
    assert result["errors"] == {"base": "service_error"}

    result = await _send(hass, result, {"security_token": "new"})
    result = await _answer(hass, result, check, None)
    assert result["type"] is FlowResultType.ABORT
    assert entry.data["security_token"] == "new"


def test_the_progress_has_a_text_in_every_language() -> None:
    for file in TRANSLATIONS.glob("*.json"):
        assert "{provider}" in json.loads(file.read_text(encoding="utf-8"))["config"]["progress"]["check_token"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("services", "zone", "seconds"),
    [
        pytest.param(["entsoe"], "DE-LU", 60, id="alone"),
        pytest.param(["entsoe", "smard"], "DE-LU", 30, id="with-a-stand-in"),
        pytest.param(["smard", "entsoe"], "DE-LU", 60, id="as-the-stand-in"),
        pytest.param(["entsoe", "smard"], "ES", 60, id="stand-in-without-the-zone"),
    ],
)
async def test_how_long_entso_e_is_waited_for(services: list[str], zone: str, seconds: int) -> None:
    """Not as long where another service could deliver meanwhile."""
    now = datetime(2026, 12, 29, 12, tzinfo=ZoneInfo("Europe/Berlin"))
    provider = ElectricityPricesExchangeProvider(
        {"services": services, "security_token": TOKEN}, session=AsyncMock(), user_agent="test", now=lambda: now
    )
    asked = AsyncMock(return_value=document(series({1: 100.0}, start=FIRST_DAY, end=FIRST_DAY + timedelta(days=8))))
    with (
        patch("custom_components.electricity_prices.api.entsoe.client.async_get", asked),
        patch(
            "custom_components.electricity_prices.api.smard.service.ElectricityPricesSmardService.async_get_prices",
            AsyncMock(return_value=[]),
        ),
    ):
        await provider.async_get_prices(ZONES[zone].as_home(), now, now + timedelta(hours=1))

    assert {call.kwargs["timeout"] for call in asked.await_args_list} == {seconds}
