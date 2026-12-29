"""The help in the setup: which price source suits whom, and the way from the questions to a created entry."""

from itertools import product
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import (
    EXCHANGE_SERVICES,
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
        EXCHANGE_SERVICES,
        exchange="exchange",
        country=country,
        supplier=supplier,
        pricing=pricing,
        new_account=new_account,
        feed_in=feed_in,
    )


CASES = [
    pytest.param(
        ("DE", "tibber"), Case.FINISHED, "tibber", ("exchange",), ("energy_charts",), id="tibber-customer-germany"
    ),
    pytest.param(
        ("NO", "tibber"),
        Case.PARTIAL,
        "tibber",
        ("exchange",),
        ("entsoe", "energy_charts"),
        id="tibber-customer-norway",
    ),
    pytest.param(
        ("DE", "tibber", Pricing.EXCHANGE, False),
        Case.FINISHED,
        "tibber",
        ("exchange",),
        ("energy_charts",),
        id="own-supplier-needs-no-further-account",
    ),
    pytest.param(
        ("DE", "octopus_germany", Pricing.FIXED),
        Case.FINISHED,
        "octopus_germany",
        ("exchange",),
        ("energy_charts",),
        id="octopus-customer-germany",
    ),
    pytest.param(
        ("AT", "octopus_germany"), Case.EXCHANGE, "exchange", (), ("energy_charts",), id="octopus-customer-elsewhere"
    ),
    pytest.param(("DE", None), Case.EXCHANGE, "exchange", (), ("energy_charts",), id="another-supplier-germany"),
    pytest.param(("LU", None), Case.EXCHANGE, "exchange", (), ("energy_charts",), id="luxembourg-shares-the-zone"),
    pytest.param(
        ("DE", None, Pricing.UNKNOWN), Case.EXCHANGE, "exchange", (), ("energy_charts",), id="pricing-unknown"
    ),
    pytest.param(("ES", None), Case.EXCHANGE, "exchange", (), ("entsoe",), id="spain"),
    pytest.param(("NO", None), Case.EXCHANGE, "exchange", (), ("entsoe", "energy_charts"), id="norway-with-five-zones"),
    pytest.param(
        ("NO", None, Pricing.EXCHANGE, False),
        Case.EXCHANGE,
        "exchange",
        (),
        ("energy_charts",),
        id="norway-without-account-has-only-one-zone",
    ),
    pytest.param(("IE", None), Case.EXCHANGE, "exchange", (), ("entsoe",), id="ireland"),
    pytest.param(
        ("ES", None, Pricing.EXCHANGE, False), Case.NEEDS_ACCOUNT, None, ("exchange",), ("entsoe",), id="no-account"
    ),
    pytest.param(("DE", None, Pricing.FIXED), Case.FIXED, "exchange", (), ("energy_charts",), id="fixed-price"),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY), Case.TIME_OF_DAY, "exchange", (), ("energy_charts",), id="high-low"
    ),
    pytest.param(
        ("DE", None, Pricing.FIXED, True, FeedIn.EXCHANGE),
        Case.FEED_IN,
        "exchange",
        (),
        ("energy_charts",),
        id="fixed-price-feed-in-at-the-exchange",
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.EXCHANGE),
        Case.FEED_IN,
        "exchange",
        (),
        ("energy_charts",),
        id="high-low-feed-in-at-the-exchange",
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.FIXED),
        Case.TIME_OF_DAY,
        "exchange",
        (),
        ("energy_charts",),
        id="high-low-fixed-payment",
    ),
    pytest.param(
        ("DE", None, Pricing.FIXED, True, FeedIn.FIXED),
        Case.FIXED,
        "exchange",
        (),
        ("energy_charts",),
        id="nothing-to-plan",
    ),
    pytest.param(
        ("DE", None, Pricing.EXCHANGE, True, FeedIn.FIXED),
        Case.EXCHANGE,
        "exchange",
        (),
        ("energy_charts",),
        id="payment-changes-nothing-at-the-exchange",
    ),
    pytest.param(("FI", None), Case.EXCHANGE, "exchange", (), ("entsoe",), id="finland"),
    pytest.param(
        ("FI", None, Pricing.EXCHANGE, False),
        Case.EXCHANGE,
        "exchange",
        (),
        ("nord_pool",),
        id="finland-without-account",
    ),
    pytest.param(
        ("EE", None, Pricing.EXCHANGE, False),
        Case.EXCHANGE,
        "exchange",
        (),
        ("nord_pool",),
        id="estonia-without-account",
    ),
    pytest.param(
        ("FI", None, Pricing.FIXED, False),
        Case.FIXED,
        "exchange",
        (),
        ("nord_pool",),
        id="finland-fixed-without-account",
    ),
    pytest.param(
        ("DE", None, Pricing.TIME_OF_DAY, True, FeedIn.UNPAID),
        Case.TIME_OF_DAY,
        "exchange",
        (),
        ("energy_charts",),
        id="unpaid-feed-in-counts-like-none",
    ),
    pytest.param(("US", None), Case.NO_DATA, None, (), (), id="country-without-source"),
    pytest.param(("GB", "octopus_germany"), Case.NO_DATA, None, (), (), id="octopus-customer-without-data"),
]


@pytest.mark.unit
@pytest.mark.parametrize(("answers", "case", "recommended", "alternatives", "services"), CASES)
def test_the_advice(
    answers: tuple[Any, ...],
    case: Case,
    recommended: str | None,
    alternatives: tuple[str, ...],
    services: tuple[str, ...],
) -> None:
    """One household, one recommendation, and for exchange prices which services in which order."""
    defaults = (Pricing.EXCHANGE, True, FeedIn.NONE)
    country, supplier, pricing, new_account, feed_in = (*answers, *defaults[len(answers) - 2 :])
    advice = _advise(country, supplier, pricing, new_account=new_account, feed_in=feed_in)

    assert (advice.case, advice.recommended, advice.alternatives, advice.services) == (
        case,
        recommended,
        alternatives,
        services,
    )


@pytest.mark.unit
def test_the_zones_of_the_recommendation_are_those_of_the_country() -> None:
    """Somebody in NO1 has to see that the zone is there, or that it is not."""
    assert _advise("NO").zones == ("NO1", "NO2", "NO3", "NO4", "NO5")
    assert _advise("NO", new_account=False).zones == ("NO2",)
    assert _advise("LU").zones == ("DE-LU",)


@pytest.mark.unit
def test_a_service_against_the_terms_of_its_website_only_where_nothing_else_fits() -> None:
    """It is chosen only where every other service would need an account that is not wanted, and never as a stand-in."""
    against_terms = {
        key
        for key, service in EXCHANGE_SERVICES.items()
        if ElectricityPricesReservation.TERMS in service.profile.reservations
    }
    assert against_terms == {"nord_pool"}

    for advice in _reachable():
        assert not against_terms & set(advice.services[1:]), advice
        if set(advice.services[:1]) & against_terms:
            others = [
                key
                for key, service in EXCHANGE_SERVICES.items()
                if key not in against_terms and set(advice.zones) & service.profile.zones
            ]
            assert all(EXCHANGE_SERVICES[key].credentials for key in others), advice
    assert _advise("FI").services == ("entsoe",)
    assert _advise("FI", new_account=False).services == ("nord_pool",)


@pytest.mark.unit
def test_every_source_says_what_it_covers() -> None:
    """A source without this never shows up in the help, or everywhere."""
    for key, service in EXCHANGE_SERVICES.items():
        assert service.profile.zones, key
        assert service.profile.zones <= ZONES.keys(), key
    for key, provider in PROVIDERS.items():
        assert provider.profile.supplier or provider.profile.zones, key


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
        name = advice.services[0] if advice.recommended == "exchange" else advice.recommended
        step_id = f"{advice.case}_{name}" if name else str(advice.case)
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


def _preselected(result: dict[str, Any]) -> list[str]:
    """Return the services the form of the setup starts with, in their order."""
    return [value for key in result["data_schema"].schema if (value := (key.description or {}).get("suggested_value"))]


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
    assert result["menu_options"] == ["tibber", "exchange", "advisor"]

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
    assert result["description_placeholders"] == {"zones": "DE-LU", "services": "Energy-Charts"}

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert _preselected(result) == ["energy_charts"]
    result = await flow.async_configure(result["flow_id"], {"service_1": "energy_charts"})
    result = await flow.async_configure(result["flow_id"], {"homes": ["DE-LU"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Exchange prices"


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
    assert result["menu_options"] == ["exchange", "advisor"]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "advisor"})
    assert result["step_id"] == "advisor"
    keys = list(result["data_schema"].schema)
    assert keys[-1].description == {"suggested_value": False}, "the answers are still there"
    result = await flow.async_configure(
        result["flow_id"], {"country": "ES", "supplier": "other", "pricing": "exchange", "new_account": True}
    )
    assert result["step_id"] == "exchange_entsoe"

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert _preselected(result) == ["entsoe"]
    result = await flow.async_configure(result["flow_id"], {"service_1": "entsoe"})
    result = await flow.async_configure(result["flow_id"], {"security_token": TOKEN})
    result = await flow.async_configure(result["flow_id"], {"homes": ["ES"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["services"] == ["entsoe"]


@pytest.mark.integration
@pytest.mark.usefixtures("mock_setup_entry")
async def test_nord_pool_reached_from_the_help_still_asks_for_the_confirmation(hass: HomeAssistant) -> None:
    """Where nothing else works without an account; the terms are said and the box has to be ticked."""
    hass.config.country = "FI"
    flow = hass.config_entries.flow

    result = await _ask(hass, "other", new_account=False)
    assert result["step_id"] == "exchange_nord_pool"
    assert result["menu_options"] == ["exchange", "advisor"]

    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    assert _preselected(result) == ["nord_pool"]
    result = await flow.async_configure(result["flow_id"], {"service_1": "nord_pool"})
    assert result["step_id"] == "service_nord_pool"
    result = await flow.async_configure(result["flow_id"], {"confirm": False})
    assert result["errors"] == {"base": "not_confirmed"}
    result = await flow.async_configure(result["flow_id"], {"confirm": True})
    result = await flow.async_configure(result["flow_id"], {"homes": ["FI"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["services"] == ["nord_pool"]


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
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"service_1": "energy_charts"})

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


@pytest.mark.integration
async def test_norway_starts_with_two_services(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """ENTSO-E has all five zones, and Energy-Charts stands in for the one it has without an account."""
    hass.config.country = "NO"
    result = await _ask(hass, "other")
    assert result["step_id"] == "exchange_entsoe"
    assert result["description_placeholders"]["services"] == "ENTSO-E, Energy-Charts"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})

    assert _preselected(result) == ["entsoe", "energy_charts"]
    mock_setup_entry.assert_not_called()
