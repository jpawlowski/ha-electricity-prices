"""Reading the config entries of tibber_prices: accounts, settings, unique IDs, and what is in the way."""

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.electricity_prices.api.account import ElectricityPricesHome
from custom_components.electricity_prices.const import DOMAIN, get_default_options
from custom_components.electricity_prices.utils.takeover import (
    ElectricityPricesOldHomeProblem as Problem,
    find_old_accounts,
    translate_home,
    translate_options,
)
from custom_components.electricity_prices.utils.takeover.identifiers import new_unique_ids
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from tests.conftest import TEST_HOME_ID, TEST_USER_ID, home_subentry

from .common import (
    HOME_DEVICE_NAME,
    OLD_DOMAIN,
    OLD_ENTRY_ID,
    VIEW_ID,
    old_entry,
    old_options,
    old_view,
    register_device,
    register_entity,
)

pytestmark = pytest.mark.unit

PREFIX = f"tibber_{TEST_USER_ID}_{TEST_HOME_ID}"


def test_every_setting_of_the_old_version_exists_here() -> None:
    """Only the time offset has no place in the settings of a home."""
    options = old_options()

    translated = translate_options(options)

    assert options.keys() - translated.keys() == {
        "virtual_time_offset_days",
        "virtual_time_offset_hours",
        "virtual_time_offset_minutes",
    }
    assert translated == get_default_options("EUR")


def test_changed_settings_stay_as_they_are() -> None:
    options = old_options(price_rating_threshold_low=-23, currency_display_mode="base", average_sensor_display="mean")
    options["flexibility_settings"] = {"best_price_flex": 31}

    translated = translate_options(options)

    assert translated["price_rating_threshold_low"] == -23
    assert translated["currency_display_mode"] == "base"
    assert translated["average_sensor_display"] == "mean"
    # What is missing stays missing: both integrations read the same default
    assert translated["flexibility_settings"] == {"best_price_flex": 31}
    assert options["virtual_time_offset_days"] == 0


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        pytest.param({"price_trend_min_price_change": 0.02}, (0.02, 0.015), id="base-currency"),
        pytest.param({"price_trend_min_price_change": 0.5}, (0.005, 0.00015), id="one-in-cents"),
        pytest.param(
            {"price_trend_min_price_change": 0, "price_trend_min_price_change_strongly": 1.5}, (0, 0.015), id="disabled"
        ),
    ],
)
def test_noise_floors_in_cents_become_the_base_currency(
    changes: dict[str, float], expected: tuple[float, float]
) -> None:
    """The old integration converts both together, as soon as one exceeds its limit."""
    options = old_options(**{"price_trend_min_price_change_strongly": 0.015, **changes})

    translated = translate_options(options)

    assert (
        translated["price_trend_min_price_change"],
        translated["price_trend_min_price_change_strongly"],
    ) == pytest.approx(expected)


def test_leftovers_of_older_versions_go() -> None:
    options = old_options(volatility_low_threshold=5)
    options["relaxation_and_target_periods"]["relaxation_step_best"] = 25
    del options["currency_display_mode"]

    translated = translate_options(options)

    assert "volatility_low_threshold" not in translated
    assert "relaxation_step_best" not in translated["relaxation_and_target_periods"]
    assert translated["currency_display_mode"] == "subunit"


def test_a_home_keeps_the_id_of_its_entry_and_views_keep_theirs() -> None:
    entry = old_entry(views=[old_view()])

    home, view = translate_home(entry, title=HOME_DEVICE_NAME)

    assert (home.subentry_id, home.subentry_type, home.unique_id) == (OLD_ENTRY_ID, "home", TEST_HOME_ID)
    assert home.title == HOME_DEVICE_NAME
    assert dict(home.data) == dict(home_subentry()["data"])
    assert (view.subentry_id, view.subentry_type) == (VIEW_ID, "time_travel")
    assert view.unique_id == f"{TEST_HOME_ID}_hist_d-7h0m0"
    assert view.title == entry.subentries[VIEW_ID].title
    assert dict(view.data) == {**entry.subentries[VIEW_ID].data, "home_id": TEST_HOME_ID}


def test_the_home_as_the_source_describes_it_now_wins() -> None:
    now = ElectricityPricesHome(
        id=TEST_HOME_ID, name="Cabin", address=None, timezone="Europe/Oslo", country="NO", currency="NOK"
    )

    [home] = translate_home(old_entry(), home=now)

    assert home.title == "Cabin"
    assert home.data["home"]["currency"] == "NOK"


def test_homes_are_grouped_by_account(hass: HomeAssistant) -> None:
    for entry in (
        old_entry("a1", home_id="home-1", token="stale"),
        old_entry("a2", home_id="home-2", token="fresh"),
        old_entry("b1", home_id="home-3", user_id="user-2"),
    ):
        entry.add_to_hass(hass)
    ignored = MockConfigEntry(domain=OLD_DOMAIN, source=SOURCE_IGNORE, unique_id="x")
    ignored.add_to_hass(hass)

    first, second = find_old_accounts(hass)

    assert (first.unique_id, second.unique_id) == ("tibber_user-1", "tibber_user-2")
    assert [home.entry.entry_id for home in first.homes] == ["a1", "a2"]
    assert first.tokens == ("stale", "fresh")
    assert first.name == "test@example.com"
    assert first.target is None
    assert first.can_be_taken_over
    assert second.can_be_taken_over


def test_nothing_is_offered_without_the_old_integration(hass: HomeAssistant, config_entry: MockConfigEntry) -> None:
    config_entry.add_to_hass(hass)

    assert find_old_accounts(hass) == []


def _too_new_minor(hass: HomeAssistant) -> None:
    old_entry(version=(1, 4)).add_to_hass(hass)


def _too_new(hass: HomeAssistant) -> None:
    old_entry(version=(2, 0)).add_to_hass(hass)


def _outdated(hass: HomeAssistant) -> None:
    old_entry(version=(1, 2)).add_to_hass(hass)


def _last_run_by_a_beta(hass: HomeAssistant) -> None:
    entry = old_entry()
    entry.add_to_hass(hass)
    register_device(hass, entry, sw_version="1.1.0-beta.2")


def _without_a_home(hass: HomeAssistant) -> None:
    MockConfigEntry(domain=OLD_DOMAIN, minor_version=3, unique_id="user-1_home-1").add_to_hass(hass)


def _unique_id_of_another_form(hass: HomeAssistant) -> None:
    entry = old_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, unique_id="something")


def _set_up_here(hass: HomeAssistant) -> None:
    old_entry().add_to_hass(hass)
    _account(hass, [home_subentry()])


def _account_disabled(hass: HomeAssistant) -> None:
    old_entry().add_to_hass(hass)
    _account(hass, [], disabled_by=ConfigEntryDisabler.USER)


def _entity_ids_taken(hass: HomeAssistant) -> None:
    entry = old_entry()
    entry.add_to_hass(hass)
    register_entity(hass, entry, f"{OLD_ENTRY_ID}_current_interval_price")
    er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{PREFIX}_current_interval_price")


def _device_id_taken(hass: HomeAssistant) -> None:
    entry = old_entry()
    entry.add_to_hass(hass)
    register_device(hass, entry)
    account = _account(hass, [])
    dr.async_get(hass).async_get_or_create(config_entry_id=account.entry_id, identifiers={(DOMAIN, PREFIX)})


def _account(hass: HomeAssistant, homes: list[Any], **changes: Any) -> MockConfigEntry:
    """Add the entry of the account here."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"tibber_{TEST_USER_ID}",
        data={"provider": "tibber"},
        subentries_data=homes,
        **changes,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.mark.parametrize(
    ("prepare", "problem"),
    [
        pytest.param(_too_new, Problem.TOO_NEW, id="newer-major"),
        pytest.param(_too_new_minor, Problem.TOO_NEW, id="newer-minor"),
        pytest.param(_outdated, Problem.OUTDATED, id="older-entry"),
        pytest.param(_last_run_by_a_beta, Problem.OUTDATED, id="older-release"),
        pytest.param(_without_a_home, Problem.UNREADABLE, id="no-home"),
        pytest.param(_unique_id_of_another_form, Problem.UNREADABLE, id="no-account"),
        pytest.param(_set_up_here, Problem.ALREADY_SET_UP, id="set-up-here"),
        pytest.param(_account_disabled, Problem.ACCOUNT_DISABLED, id="account-disabled"),
        pytest.param(_entity_ids_taken, Problem.IDS_TAKEN, id="entity-taken"),
        pytest.param(_device_id_taken, Problem.IDS_TAKEN, id="device-taken"),
    ],
)
def test_what_is_in_the_way_is_named(hass: HomeAssistant, prepare: Any, problem: Problem) -> None:
    prepare(hass)

    [account] = find_old_accounts(hass)

    assert [home.problem for home in account.homes] == [problem]
    assert not account.can_be_taken_over


def test_one_home_in_the_way_keeps_the_account_back(hass: HomeAssistant) -> None:
    old_entry("a1", home_id="home-1").add_to_hass(hass)
    old_entry("a2", home_id="home-2", version=(1, 2)).add_to_hass(hass)

    [account] = find_old_accounts(hass)

    assert [home.problem for home in account.homes] == [None, Problem.OUTDATED]
    assert not account.can_be_taken_over


def test_an_account_with_other_homes_here_takes_the_old_ones(hass: HomeAssistant) -> None:
    old_entry().add_to_hass(hass)
    account_here = _account(hass, [home_subentry(home_id="home-9")])

    [account] = find_old_accounts(hass)

    assert account.target is account_here
    assert account.can_be_taken_over


def test_a_home_that_was_taken_over_is_not_offered_again(hass: HomeAssistant) -> None:
    old_entry().add_to_hass(hass)
    _account(hass, [home_subentry(subentry_id=OLD_ENTRY_ID)])

    assert find_old_accounts(hass) == []


def test_a_disabled_home_is_marked_and_the_name_is_that_of_the_device(hass: HomeAssistant) -> None:
    entry = old_entry(disabled_by=ConfigEntryDisabler.USER)
    entry.add_to_hass(hass)
    register_device(hass, entry)

    [account] = find_old_accounts(hass)

    assert account.homes[0].is_disabled
    assert account.homes[0].name == HOME_DEVICE_NAME


def test_unique_ids_of_every_form_get_one_of_their_own(hass: HomeAssistant) -> None:
    """The regular entity gets the regular unique ID, and none is ever given out twice."""
    entry = old_entry(views=[old_view()])
    entry.add_to_hass(hass)
    expected = {
        ("sensor", f"{OLD_ENTRY_ID}_current_interval_price"): f"{PREFIX}_current_interval_price",
        ("sensor", f"{OLD_ENTRY_ID}_{VIEW_ID}_current_interval_price"): f"{PREFIX}_{VIEW_ID}_current_interval_price",
        # Numbers of 0.40, one beside its successor
        (
            "number",
            f"{entry.unique_id}_best_price_flex_override",
        ): f"{PREFIX}_{entry.unique_id}_best_price_flex_override",
        ("number", f"{OLD_ENTRY_ID}_best_price_flex_override"): f"{PREFIX}_best_price_flex_override",
        ("number", f"{entry.unique_id}_peak_price_flex_override"): f"{PREFIX}_peak_price_flex_override",
        ("sensor", f"{OLD_ENTRY_ID}_trend_change_in_minutes"): f"{PREFIX}_next_price_trend_change_in",
        ("sensor", f"{OLD_ENTRY_ID}_{VIEW_ID}_trend_change_in_minutes"): (
            f"{PREFIX}_{OLD_ENTRY_ID}_{VIEW_ID}_trend_change_in_minutes"
        ),
        ("sensor", f"{OLD_ENTRY_ID}_{VIEW_ID}_next_price_trend_change_in"): (
            f"{PREFIX}_{VIEW_ID}_next_price_trend_change_in"
        ),
        ("sensor", "of_another_form"): f"{PREFIX}_of_another_form",
    }
    entities = {
        register_entity(hass, entry, unique_id, domain=domain).id: new for (domain, unique_id), new in expected.items()
    }

    result = new_unique_ids(entry, PREFIX, er.async_entries_for_config_entry(er.async_get(hass), OLD_ENTRY_ID))

    assert result == entities
