"""The help in the setup: which price source suits whom, and the way from the questions to a created entry."""

from itertools import product
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
    PROVIDERS,
    ElectricityPricesAdvice,
    ElectricityPricesAdviceCase as Case,
    ElectricityPricesFeedIn as FeedIn,
    ElectricityPricesPricing as Pricing,
    ElectricityPricesReservation,
    advise,
)
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .test_energy_charts import ENERGY_CHARTS, energy_charts_answer
from .test_energy_charts_setup import FIRST_DAY
from .test_entsoe import API, TOKEN, document, series

TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"


def _advise(
    country: str,
    supplier: str | None = None,
    pricing: Pricing = Pricing.EXCHANGE,
    *,
    new_account: bool = True,
    feed_in: FeedIn = FeedIn.NONE,
    providers: dict[str, Any] | None = None,
) -> ElectricityPricesAdvice:
    return advise(
        providers or PROVIDERS,
        country=country,
        supplier=supplier,
        pricing=pricing,
        new_account=new_account,
        feed_in=feed_in,
    )


CASES = [
    pytest.param(
        ("DE", "tibber"),
        Case.FINISHED,
        "tibber",
        ("energy_charts", "entsoe", "nord_pool"),
        id="tibber-customer-germany",
    ),
    pytest.param(
        ("NO", "tibber"), Case.PARTIAL, "tibber", ("entsoe", "energy_charts", "nord_pool"), id="tibber-customer-norway"
    ),
    pytest.param(
        ("DE", "tibber", Pricing.EXCHANGE, False),
        Case.FINISHED,
        "tibber",
        ("energy_charts", "nord_pool", "entsoe"),
        id="own-supplier-needs-no-further-account",
    ),
    pytest.param(
        ("DE", "octopus_germany", Pricing.FIXED),
        Case.FINISHED,
        "octopus_germany",
        ("energy_charts", "entsoe", "nord_pool"),
        id="octopus-customer-germany",
    ),
    pytest.param(
        ("AT", "octopus_germany"),
        Case.EXCHANGE,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="octopus-customer-elsewhere",
    ),
    pytest.param(("DE", None), Case.EXCHANGE, "energy_charts", ("entsoe", "nord_pool"), id="another-supplier-germany"),
    pytest.param(
        ("LU", None), Case.EXCHANGE, "energy_charts", ("entsoe", "nord_pool"), id="luxembourg-shares-the-zone"
    ),
    pytest.param(
        ("DE", None, Pricing.UNKNOWN), Case.EXCHANGE, "energy_charts", ("entsoe", "nord_pool"), id="pricing-unknown"
    ),
    pytest.param(("ES", None), Case.EXCHANGE, "entsoe", (), id="spain"),
    pytest.param(("NO", None), Case.EXCHANGE, "entsoe", ("energy_charts", "nord_pool"), id="norway-with-five-zones"),
    pytest.param(
        ("NO", None, Pricing.EXCHANGE, False),
        Case.EXCHANGE,
        "energy_charts",
        ("nord_pool", "entsoe"),
        id="norway-without-account-has-only-one-zone",
    ),
    pytest.param(("IE", None), Case.EXCHANGE, "entsoe", (), id="ireland"),
    pytest.param(("ES", None, Pricing.EXCHANGE, False), Case.NEEDS_ACCOUNT, None, ("entsoe",), id="no-account"),
    pytest.param(("DE", None, Pricing.FIXED), Case.FIXED, "energy_charts", ("entsoe", "nord_pool"), id="fixed-price"),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY), Case.TIME_OF_DAY, "energy_charts", ("entsoe", "nord_pool"), id="high-low"
    ),
    pytest.param(
        ("DE", None, Pricing.FIXED, True, FeedIn.EXCHANGE),
        Case.FEED_IN,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="fixed-price-feed-in-at-the-exchange",
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.EXCHANGE),
        Case.FEED_IN,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="high-low-feed-in-at-the-exchange",
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.FIXED),
        Case.TIME_OF_DAY,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="high-low-fixed-payment",
    ),
    pytest.param(
        ("DE", None, Pricing.FIXED, True, FeedIn.FIXED),
        Case.FIXED,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="nothing-to-plan",
    ),
    pytest.param(
        ("DE", None, Pricing.EXCHANGE, True, FeedIn.FIXED),
        Case.EXCHANGE,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="payment-changes-nothing-at-the-exchange",
    ),
    pytest.param(("FI", None), Case.EXCHANGE, "entsoe", ("nord_pool",), id="finland"),
    pytest.param(
        ("FI", None, Pricing.EXCHANGE, False), Case.EXCHANGE, "nord_pool", ("entsoe",), id="finland-without-account"
    ),
    pytest.param(
        ("EE", None, Pricing.EXCHANGE, False), Case.EXCHANGE, "nord_pool", ("entsoe",), id="estonia-without-account"
    ),
    pytest.param(
        ("FI", None, Pricing.FIXED, False), Case.FIXED, "nord_pool", ("entsoe",), id="finland-fixed-without-account"
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.UNPAID),
        Case.TIME_OF_DAY,
        "energy_charts",
        ("entsoe", "nord_pool"),
        id="unpaid-feed-in-counts-like-none",
    ),
    pytest.param(("US", None), Case.NO_DATA, None, (), id="country-without-source"),
    pytest.param(("GB", "octopus_germany"), Case.NO_DATA, None, (), id="octopus-customer-without-data"),
]


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "case", "recommended", "alternatives"), CASES)
def test_the_advice(
    answers: tuple[Any, ...], case: Case, recommended: str | None, alternatives: tuple[str, ...]
) -> None:
    """One household, one recommendation, and the others that would do."""
    defaults = (Pricing.EXCHANGE, True, FeedIn.NONE)
    country, supplier, pricing, new_account, feed_in = (*answers, *defaults[len(answers) - 2 :])
    advice = _advise(country, supplier, pricing, new_account=new_account, feed_in=feed_in)

    assert (advice.case, advice.recommended, advice.alternatives) == (case, recommended, alternatives)


@pytest.mark.unit
def test_the_zones_of_the_recommendation_are_those_of_the_country() -> None:
    """Somebody in NO1 has to see that the zone is there, or that it is not."""
    assert _advise("NO").zones == ("NO1", "NO2", "NO3", "NO4", "NO5")
    assert _advise("NO", new_account=False).zones == ("NO2",)
    assert _advise("LU").zones == ("DE-LU",)


@pytest.mark.unit
def test_a_source_against_the_terms_of_its_service_is_never_first_while_another_fits() -> None:
    """It is recommended only where every other source would need an account that is not wanted."""
    against_terms = {
        key
        for key, provider in PROVIDERS.items()
        if ElectricityPricesReservation.TERMS in provider.profile.reservations
    }
    assert against_terms == {"nord_pool"}

    for advice in _reachable():
        if advice.recommended in against_terms:
            assert all(PROVIDERS[each].credentials for each in advice.alternatives), advice
    assert _advise("FI").recommended != "nord_pool"
    assert _advise("FI", new_account=False).recommended == "nord_pool"


@pytest.mark.unit
def test_every_source_says_what_it_covers() -> None:
    """A source without this never shows up in the help, or everywhere."""
    for key, provider in PROVIDERS.items():
        profile = provider.profile
        assert profile.supplier or profile.zones, key
        assert profile.zones <= ZONES.keys(), key


def _reachable() -> list[ElectricityPricesAdvice]:
    countries = {country for zone in ZONES.values() for country in zone.all_countries} | {"US"}
    countries |= {country for provider in PROVIDERS.values() for country in provider.profile.countries or ()}
    suppliers = [None, *(key for key, provider in PROVIDERS.items() if provider.profile.supplier)]
    return [
        _advise(country, supplier, pricing, new_account=new_account, feed_in=feed_in)
        for country, supplier, pricing, new_account, feed_in in product(
            countries, suppliers, Pricing, (True, False), FeedIn
        )
    ]


@pytest.mark.unit
@pytest.mark.parametrize("language", ["de", "en", "nb", "nl", "sv"])
def test_every_possible_advice_has_texts(language: str) -> None:
    """
    Every combination the ranking can return has a step with a title and a text, and a text for each menu entry.

    A source added without them fails here, not in somebody's setup.
    """
    steps = json.loads((TRANSLATIONS / f"{language}.json").read_text())["config"]["step"]
    missing = set()
    for advice in _reachable():
        step_id = f"{advice.case}_{advice.recommended}" if advice.recommended else str(advice.case)
        step = steps.get(step_id, {})
        missing |= {f"{step_id}.{each}" for each in ("title", "description") if not step.get(each)}
        options = [advice.recommended, *advice.alternatives] if advice.recommended else list(advice.alternatives)
        options += ["advisor"] if options else ["user", "advisor"]
        missing |= {f"{step_id}.menu_options.{each}" for each in options if each not in step.get("menu_options", {})}
        missing |= {
            f"{step_id}.menu_option_descriptions.{each}"
            for each in advice.alternatives
            if each not in step.get("menu_option_descriptions", {})
        }
    assert not missing


async def _ask(
    hass: HomeAssistant, supplier: str, pricing: Pricing = Pricing.EXCHANGE, *, new_account: bool = True
) -> dict[str, Any]:
    """Choose the help in the first menu and answer its questions."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert next(iter(result["menu_options"])) == "advisor"
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advisor"})
    assert result["type"] is FlowResultType.FORM
    [country, *_] = result["data_schema"].schema
    assert country.description == {"suggested_value": hass.config.country}
    return dict(
        await flow.async_configure(
            result["flow_id"],
            {"country": hass.config.country, "supplier": supplier, "pricing": pricing, "new_account": new_account},
        )
    )


@pytest.mark.integration
@pytest.mark.usefixtures("mock_api", "mock_setup_entry")
async def test_a_tibber_customer_gets_to_an_entry(hass: HomeAssistant) -> None:
    """From the help through the token to the created entry."""
    hass.config.country = "DE"
    flow = hass.config_entries.flow

    result = await _ask(hass, "tibber")
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "finished_tibber"
    assert result["menu_options"] == ["tibber", "energy_charts", "entsoe", "nord_pool", "advisor"]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "tibber"})
    result = await flow.async_configure(result["flow_id"], {"access_token": "token"})
    assert result["step_id"] == "homes"
    [key] = result["data_schema"].schema
    result = await flow.async_configure(result["flow_id"], {"homes": key.description["suggested_value"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["provider"] == "tibber"


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
@pytest.mark.usefixtures("mock_setup_entry")
async def test_a_fixed_price_gets_exchange_prices(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The help asks about feeding in, says what is possible and leads into a source without account."""
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(FIRST_DAY, [100.0] * 96))
    hass.config.country = "DE"
    flow = hass.config_entries.flow

    result = await _ask(hass, "other", Pricing.FIXED)
    assert result["step_id"] == "solar"
    result = await flow.async_configure(result["flow_id"], {"feed_in": "none"})
    assert result["step_id"] == "fixed_energy_charts"
    assert result["description_placeholders"] == {"zones": "DE-LU"}

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "energy_charts"})
    result = await flow.async_configure(result["flow_id"], {})
    result = await flow.async_configure(result["flow_id"], {"homes": ["DE-LU"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Energy-Charts"


@pytest.mark.integration
async def test_a_payment_at_the_exchange_gives_something_to_plan(hass: HomeAssistant) -> None:
    """Also with a price by time of day; answering again keeps what was said."""
    hass.config.country = "DE"
    flow = hass.config_entries.flow

    result = await _ask(hass, "other", Pricing.TIME_OF_DAY)
    result = await flow.async_configure(result["flow_id"], {"feed_in": "exchange"})
    assert result["step_id"] == "feed_in_energy_charts"

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advisor"})
    result = await flow.async_configure(
        result["flow_id"], {"country": "DE", "supplier": "other", "pricing": "fixed", "new_account": True}
    )
    assert result["step_id"] == "solar"
    [key] = result["data_schema"].schema
    assert key.description == {"suggested_value": "exchange"}


@pytest.mark.integration
@pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")
@pytest.mark.usefixtures("mock_setup_entry")
async def test_without_an_account_it_says_what_one_would_give(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Answering again is possible, and so is going on with the account after all."""
    aioclient_mock.get(API, text=document(series({1: 1.0})))
    hass.config.country = "ES"
    flow = hass.config_entries.flow

    result = await _ask(hass, "other", new_account=False)
    assert result["step_id"] == "needs_account"
    assert result["menu_options"] == ["entsoe", "advisor"]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advisor"})
    assert result["step_id"] == "advisor"
    keys = list(result["data_schema"].schema)
    assert keys[-1].description == {"suggested_value": False}, "the answers are still there"
    result = await flow.async_configure(
        result["flow_id"], {"country": "ES", "supplier": "other", "pricing": "exchange", "new_account": True}
    )
    assert result["step_id"] == "exchange_entsoe"

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "entsoe"})
    result = await flow.async_configure(result["flow_id"], {"security_token": TOKEN})
    result = await flow.async_configure(result["flow_id"], {"homes": ["ES"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["provider"] == "entsoe"


@pytest.mark.integration
@pytest.mark.usefixtures("mock_setup_entry")
async def test_nord_pool_reached_from_the_help_still_asks_for_the_confirmation(hass: HomeAssistant) -> None:
    """Where nothing else works without an account; the terms are said and the box has to be ticked."""
    hass.config.country = "FI"
    flow = hass.config_entries.flow

    result = await _ask(hass, "other", new_account=False)
    assert result["step_id"] == "exchange_nord_pool"
    assert result["menu_options"] == ["nord_pool", "entsoe", "advisor"]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "nord_pool"})
    assert result["step_id"] == "nord_pool"
    result = await flow.async_configure(result["flow_id"], {"confirm": False})
    assert result["errors"] == {"base": "not_confirmed"}
    result = await flow.async_configure(result["flow_id"], {"confirm": True})
    result = await flow.async_configure(result["flow_id"], {"homes": ["FI"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["provider"] == "nord_pool"


@pytest.mark.integration
@pytest.mark.parametrize(("country", "zone"), [("AT", "AT"), ("LU", "DE-LU")])
async def test_the_zone_of_the_country_that_was_answered_is_suggested(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, country: str, zone: str
) -> None:
    """The home need not be where Home Assistant is set to."""
    hass.config.country = "DE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advisor"})
    answers = {"country": country, "supplier": "other", "pricing": "exchange", "new_account": False}
    result = await flow.async_configure(result["flow_id"], answers)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "energy_charts"})
    result = await flow.async_configure(result["flow_id"], {})

    [zones] = result["data_schema"].schema
    assert zones.description == {"suggested_value": [zone]}
    mock_setup_entry.assert_not_called()


@pytest.mark.integration
async def test_a_country_without_data_says_so(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """There is nothing to set up, but the list of all sources is a step away."""
    hass.config.country = "US"

    result = await _ask(hass, "other")
    assert result["step_id"] == "no_data"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "user"})
    assert result["step_id"] == "user"
    mock_setup_entry.assert_not_called()
