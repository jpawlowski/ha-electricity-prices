"""Subentry flow for electricity_prices: add a home of the connected account, or change the settings of one."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.api import FORECAST_SOURCE, normalize_server_url
from custom_components.electricity_prices.config_flow_handler.entity_check import (
    check_chart_data_export_enabled,
    check_relevant_entities_enabled,
    format_sensor_names_for_warning,
)
from custom_components.electricity_prices.config_flow_handler.schemas import (
    CONF_COMPONENTS,
    CONF_CONFIRM_REPLACE,
    CONF_SOURCE_HOME,
    FEED_IN_KINDS_LABELS,
    ConfigOverrides,
    from_form,
    get_best_price_schema,
    get_chart_data_export_schema,
    get_display_settings_schema,
    get_feed_in_schema,
    get_home_name_schema,
    get_home_schema,
    get_options_init_schema,
    get_peak_price_schema,
    get_price_forecast_schema,
    get_price_level_schema,
    get_price_rating_schema,
    get_price_trend_schema,
    get_reset_to_defaults_schema,
    get_source_home_schema,
    get_volatility_schema,
    kind_label,
    to_form,
)
from custom_components.electricity_prices.config_flow_handler.validators import (
    async_check_credentials,
    has_empty_fixed_price,
    has_fixed_price,
    validate_best_price_distance_percentage,
    validate_distance_percentage,
    validate_flex_percentage,
    validate_gap_count,
    validate_min_periods,
    validate_period_length,
    validate_price_components,
    validate_price_rating_threshold_high,
    validate_price_rating_threshold_low,
    validate_price_rating_thresholds,
    validate_price_trend_falling,
    validate_price_trend_rising,
    validate_price_trend_strongly_falling,
    validate_price_trend_strongly_rising,
    validate_relaxation_attempts,
    validate_volatility_threshold_high,
    validate_volatility_threshold_moderate,
    validate_volatility_threshold_very_high,
    validate_volatility_thresholds,
)
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_NAME,
    CONF_BEST_PRICE_FLEX,
    CONF_BEST_PRICE_MAX_LEVEL_GAP_COUNT,
    CONF_BEST_PRICE_MIN_DISTANCE_FROM_AVG,
    CONF_BEST_PRICE_MIN_PERIOD_LENGTH,
    CONF_CURRENCY_DISPLAY_MODE,
    CONF_FEED_IN,
    CONF_FEES_ANSWER,
    CONF_FORECAST_SERVER,
    CONF_HOME,
    CONF_HOME_ID,
    CONF_HOURLY_BILLING,
    CONF_MIN_PERIODS_BEST,
    CONF_MIN_PERIODS_PEAK,
    CONF_OPTIONS,
    CONF_PEAK_PRICE_FLEX,
    CONF_PEAK_PRICE_MAX_LEVEL_GAP_COUNT,
    CONF_PEAK_PRICE_MIN_DISTANCE_FROM_AVG,
    CONF_PEAK_PRICE_MIN_PERIOD_LENGTH,
    CONF_PRICE_COMPONENTS,
    CONF_PRICE_FORECAST,
    CONF_PRICE_RATING_THRESHOLD_HIGH,
    CONF_PRICE_RATING_THRESHOLD_LOW,
    CONF_PRICE_TREND_MIN_PRICE_CHANGE,
    CONF_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY,
    CONF_PRICE_TREND_THRESHOLD_FALLING,
    CONF_PRICE_TREND_THRESHOLD_RISING,
    CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING,
    CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING,
    CONF_RELAXATION_ATTEMPTS_BEST,
    CONF_RELAXATION_ATTEMPTS_PEAK,
    CONF_VOLATILITY_THRESHOLD_HIGH,
    CONF_VOLATILITY_THRESHOLD_MODERATE,
    CONF_VOLATILITY_THRESHOLD_VERY_HIGH,
    CONF_WIND_SUN,
    DEFAULT_VOLATILITY_THRESHOLD_HIGH,
    DEFAULT_VOLATILITY_THRESHOLD_MODERATE,
    DEFAULT_VOLATILITY_THRESHOLD_VERY_HIGH,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
    get_default_options,
    get_display_unit_factor,
    get_display_unit_string,
)
from custom_components.electricity_prices.coordinator.price_completion import average_hours
from custom_components.electricity_prices.logic.price.templates import get_feed_in_template
from custom_components.electricity_prices.time_travel import build_log_prefix
from custom_components.electricity_prices.utils.average import clock_hour_key
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import (
    ElectricityPricesHomeConfig,
    country_of,
    iter_home_configs,
    new_home_key,
)
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
from custom_components.electricity_prices.utils.providers import find_provider, get_provider, source_name
from custom_components.electricity_prices.utils.translations import async_load_translations, get_translation
from homeassistant.config_entries import ConfigSubentryData, ConfigSubentryFlow, SubentryFlowResult
from homeassistant.const import CONF_NAME
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.selector import BooleanSelector, SelectOptionDict
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .fees import ElectricityPricesFeesSteps, fees_missing, lacks_fees, price_components_page
from .homes import async_home_options, get_home_error, home_option, home_subentry_data, home_title
from .source_change import (
    ElectricityPricesReplacedHome,
    ElectricityPricesSourceTarget,
    async_change_source,
    async_check_prices,
    async_list_targets,
    check_can_change,
    describe_change,
    describe_replaced,
    format_change,
    format_no_target,
    format_sources,
    options_for_currency,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesHome

_LOGGER = logging.getLogger(__name__)


class ElectricityPricesHomeFlowHandler(ElectricityPricesFeesSteps, ConfigSubentryFlow):
    """Add a home of the connected account, or change the settings of one."""

    def __init__(self) -> None:
        """Initialize the flow."""
        super().__init__()
        self._options: dict[str, Any] = {}
        self._account: ElectricityPricesAccount | None = None
        # The zone chosen for a further home, while the user names it
        self._zone: ElectricityPricesHome | None = None
        self._targets: dict[str, ElectricityPricesSourceTarget] = {}
        self._target: ElectricityPricesSourceTarget | None = None
        self._replaced: ElectricityPricesReplacedHome | None = None
        # The new home and the name the user gave it, while fees and taxes are asked for
        self._new_home: tuple[ElectricityPricesHome, str | None] | None = None
        # What the page of the targets says about the sources that could not be asked
        self._targets_note = ""

    def _merge_section_data(self, user_input: dict[str, Any]) -> None:
        """
        Merge section data from form input into options.

        Home Assistant forms with section() return nested dicts like:
        {"section_name": {"setting1": value1, "setting2": value2}}

        We need to preserve this structure in the options of the home.

        Args:
            user_input: Nested user input from form with sections

        """
        for section_key, section_data in user_input.items():
            if isinstance(section_data, dict):
                # This is a section - ensure the section exists in options
                if section_key not in self._options:
                    self._options[section_key] = {}
                # Update the section with new values
                self._options[section_key].update(section_data)
            else:
                # This is a direct value - keep it as is
                self._options[section_key] = section_data

    @property
    def _home_config(self) -> ElectricityPricesHomeConfig:
        """Return the home whose settings are being changed."""
        return ElectricityPricesHomeConfig(self._get_entry(), self._get_reconfigure_subentry())

    def _save_options_if_changed(self) -> None:
        """Save the settings; Home Assistant skips the update listeners when nothing changed."""
        subentry = self._get_reconfigure_subentry()
        self.hass.config_entries.async_update_subentry(
            self._get_entry(), subentry, data={**subentry.data, CONF_OPTIONS: deepcopy(self._options)}
        )

    def _get_entity_warning_placeholders(self, step_id: str) -> dict[str, str]:
        """
        Get description placeholders for entity availability warning.

        Checks if any relevant entities for the step are enabled.
        If not, adds a warning placeholder to display in the form description.

        Args:
            step_id: The step ID

        Returns:
            Dictionary with placeholder keys for the form description

        """
        has_enabled, example_sensors = check_relevant_entities_enabled(
            self.hass, self._home_config.subentry_id, step_id
        )

        if has_enabled:
            # No warning needed - return empty placeholder
            return {"entity_warning": ""}

        # Build warning message with example sensor names
        sensor_names = format_sensor_names_for_warning(example_sensors)
        return {
            "entity_warning": f"\n\n⚠️ **Note:** No sensors affected by these settings are currently enabled. "
            f"To use these settings, first enable relevant sensors like *{sensor_names}* "
            f"in **Settings → Devices & Services → Electricity Prices → Entities**."
        }

    def _get_enabled_config_entities(self) -> set[str]:
        """
        Get config keys that have their config entity enabled.

        Checks the entity registry for number/switch entities that override
        config values. Returns the config_key for each enabled entity.

        Returns:
            Set of config keys (e.g., "best_price_flex", "enable_min_periods_best")

        """
        enabled_keys: set[str] = set()
        ent_reg = er.async_get(self.hass)

        _LOGGER.debug(
            "Checking for enabled config override entities for home %s",
            self._home_config.subentry_id,
        )

        # Map entity keys to their config keys
        # Entity keys are defined in number/definitions.py and switch/definitions.py
        override_entities = {
            # Number entities (best price)
            "number.best_price_flex_override": "best_price_flex",
            "number.best_price_min_distance_override": "best_price_min_distance_from_avg",
            "number.best_price_min_period_length_override": "best_price_min_period_length",
            "number.best_price_min_periods_override": "min_periods_best",
            "number.best_price_relaxation_attempts_override": "relaxation_attempts_best",
            "number.best_price_gap_count_override": "best_price_max_level_gap_count",
            # Number entities (peak price)
            "number.peak_price_flex_override": "peak_price_flex",
            "number.peak_price_min_distance_override": "peak_price_min_distance_from_avg",
            "number.peak_price_min_period_length_override": "peak_price_min_period_length",
            "number.peak_price_min_periods_override": "min_periods_peak",
            "number.peak_price_relaxation_attempts_override": "relaxation_attempts_peak",
            "number.peak_price_gap_count_override": "peak_price_max_level_gap_count",
            # Switch entities
            "switch.best_price_enable_relaxation_override": "enable_min_periods_best",
            "switch.peak_price_enable_relaxation_override": "enable_min_periods_peak",
        }

        entry_entities = er.async_entries_for_config_entry(ent_reg, self._get_entry().entry_id)

        # Entity IDs include the device name, so match on the unique_id suffix
        for entity_id_suffix, config_key in override_entities.items():
            domain, entity_key = entity_id_suffix.split(".", 1)

            for entity_entry in entry_entities:
                if (
                    entity_entry.domain == domain
                    and entity_entry.config_subentry_id == self._home_config.subentry_id
                    and entity_entry.unique_id
                    and entity_entry.unique_id.endswith(entity_key)
                    and not entity_entry.disabled
                ):
                    _LOGGER.debug(
                        "Found enabled config override entity: %s -> config_key=%s",
                        entity_id_suffix,
                        config_key,
                    )
                    enabled_keys.add(config_key)
                    break

        _LOGGER.debug("Enabled config override keys: %s", enabled_keys)
        return enabled_keys

    def _get_active_overrides(self) -> ConfigOverrides:
        """
        Build override dict from enabled config entities.

        Returns a dict structure compatible with schema functions.
        """
        enabled_keys = self._get_enabled_config_entities()
        if not enabled_keys:
            _LOGGER.debug("No enabled config override entities found")
            return {}

        # Build structure expected by schema: {section: {key: True}}
        # Section doesn't matter for read_only check, we just need the key present
        overrides: ConfigOverrides = {"_enabled": {}}
        for key in enabled_keys:
            overrides["_enabled"][key] = True

        _LOGGER.debug("Active overrides structure: %s", overrides)
        return overrides

    def _get_override_warning_placeholder(self, step_id: str, overrides: ConfigOverrides) -> dict[str, str]:
        """
        Get description placeholder for config override warning.

        Args:
            step_id: The step ID (e.g., "best_price", "peak_price")
            overrides: Active overrides dictionary

        Returns:
            Dictionary with 'override_warning' placeholder

        """
        # Define which config keys belong to each step
        step_keys: dict[str, set[str]] = {
            "best_price": {
                "best_price_flex",
                "best_price_min_distance_from_avg",
                "best_price_min_period_length",
                "min_periods_best",
                "relaxation_attempts_best",
                "enable_min_periods_best",
            },
            "peak_price": {
                "peak_price_flex",
                "peak_price_min_distance_from_avg",
                "peak_price_min_period_length",
                "min_periods_peak",
                "relaxation_attempts_peak",
                "enable_min_periods_peak",
            },
        }

        keys_to_check = step_keys.get(step_id, set())
        enabled_keys = overrides.get("_enabled", {})
        override_count = sum(1 for k in enabled_keys if k in keys_to_check)

        if override_count > 0:
            field_word = "field is" if override_count == 1 else "fields are"
            return {
                "override_warning": (
                    f"\n\n🔒 **{override_count} {field_word} managed by configuration entities** "
                    "(grayed out). Disable the config entity to edit here, "
                    "or change the value directly via the entity."
                )
            }
        return {"override_warning": ""}

    async def _get_override_translations(self) -> dict[str, Any]:
        """
        Load override translations from common section.

        Uses the system language setting from Home Assistant.
        Note: HA Options Flow does not provide user_id in context,
        so we cannot determine the individual user's language preference.

        Returns:
            Dictionary with override_warning_template, override_warning_and,
            and override_field_label_* keys for each config field.

        """
        # Use system language - HA Options Flow context doesn't include user_id
        language = self.hass.config.language or "en"
        _LOGGER.debug("Loading override translations for language: %s", language)
        translations: dict[str, Any] = {}
        await async_load_translations(self.hass, language)

        # Load template and connector from common section
        template = get_translation(["common", "override_warning_template"], language)
        if template:
            translations["override_warning_template"] = template

        and_connector = get_translation(["common", "override_warning_and"], language)
        if and_connector:
            translations["override_warning_and"] = and_connector

        # Load flat field label translations
        field_keys = [
            "best_price_min_period_length",
            "best_price_max_level_gap_count",
            "best_price_flex",
            "best_price_min_distance_from_avg",
            "enable_min_periods_best",
            "min_periods_best",
            "relaxation_attempts_best",
            "peak_price_min_period_length",
            "peak_price_max_level_gap_count",
            "peak_price_flex",
            "peak_price_min_distance_from_avg",
            "enable_min_periods_peak",
            "min_periods_peak",
            "relaxation_attempts_peak",
        ]
        for field_key in field_keys:
            translation_key = f"override_field_label_{field_key}"
            label = get_translation(["common", translation_key], language)
            if label:
                translations[translation_key] = label

        return translations

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Offer the homes of the account that are not set up yet, or every price zone."""
        entry = self._get_entry()
        if (provider := find_provider(entry)) is None:
            return self.async_abort(reason="source_gone")
        await async_load_translations(self.hass, self.hass.config.language)
        placeholders = {"provider": source_name(provider, self.hass.config.language)}
        if self._account is None:
            account, error = await async_check_credentials(self.hass, provider, entry.data)
            if account is None:
                return self.async_abort(reason=error or "unknown", description_placeholders=placeholders)
            self._account = account

        configured = {home_config.home_id for home_config in iter_home_configs(entry)}
        # A price zone can be there any number of times, a home of an account once
        homes = [home for home in self._account.homes if provider.offers_zones or home.id not in configured]
        if not homes:
            return self.async_abort(reason="already_configured", description_placeholders=placeholders)

        errors = {}
        if user_input is not None:
            home = next((home for home in homes if home.id == user_input[CONF_HOME_ID]), None)
            if home is None:
                return self.async_abort(reason="already_configured", description_placeholders=placeholders)
            if error := get_home_error(home):
                errors = {CONF_HOME_ID: error}
                placeholders["homes"] = home.name or home.id
            elif provider.offers_zones and (home.id in configured or home_title(home) in self._home_titles()):
                self._zone = home
                return await self.async_step_name()
            else:
                return await self._async_create_home(home)

        return self.async_show_form(
            step_id="zone" if provider.offers_zones else "user",
            data_schema=get_home_schema(await async_home_options(self.hass, provider, entry.data, homes)),
            errors=errors,
            description_placeholders=placeholders,
        )

    async_step_zone = async_step_user

    async def async_step_name(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Name a further home in a price zone, to tell it from the other one."""
        zone = self._zone
        assert zone is not None
        suggestion = self._free_title(zone)

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            return await self._async_create_home(zone, title=None if name in ("", suggestion) else name)

        return self.async_show_form(
            step_id="name",
            data_schema=get_home_name_schema(suggestion),
            description_placeholders={"zone": home_title(zone)},
        )

    def _free_title(self, home: ElectricityPricesHome) -> str:
        """Return the name of the home, numbered where another home is called that already."""
        titles = self._home_titles()
        title = home_title(home)
        number = 1
        while title in titles:
            number += 1
            title = f"{home_title(home)} {number}"
        return title

    def _home_titles(self) -> set[str]:
        """Return what the homes of every price source are called."""
        return {
            home.title for entry in self.hass.config_entries.async_entries(DOMAIN) for home in iter_home_configs(entry)
        }

    async def _async_create_home(self, home: ElectricityPricesHome, *, title: str | None = None) -> SubentryFlowResult:
        """Ask for what the source leaves out, then add the home to the entry."""
        self._new_home = (home, title)
        provider = get_provider(self._get_entry())
        subentry = home_subentry_data(home, title=title or (self._free_title(home) if provider.offers_zones else None))
        return await self._async_ask_fees(provider, [subentry])

    async def _async_fees_done(self, homes: list[ConfigSubentryData]) -> SubentryFlowResult:
        """Add the new home, or move the one being changed, with the answers."""
        subentry = homes[0]
        if self._target is not None:
            return await self._async_move_home(subentry["data"][CONF_OPTIONS])
        assert self._new_home is not None
        home, title = self._new_home
        # Settled only now: another dialog may have added a home of the same zone while the question was open
        if get_provider(self._get_entry()).offers_zones:
            title = title or self._free_title(home)
        created = home_subentry_data(home, title=title, key=new_home_key(self._get_entry(), home.id))
        subentry = ConfigSubentryData(
            subentry_type=created["subentry_type"],
            title=created["title"],
            unique_id=created["unique_id"],
            data={**created["data"], CONF_OPTIONS: subentry["data"][CONF_OPTIONS]},
        )
        return self.async_create_entry(title=subentry["title"], data=subentry["data"], unique_id=subentry["unique_id"])

    async def async_step_reconfigure(self, _user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Show the menu with the settings of the home."""
        if find_provider(self._get_entry()) is None:
            return self.async_abort(reason="source_gone")
        await async_load_translations(self.hass, self.hass.config.language)
        # Read again each time the menu opens, so it starts from what the last page saved
        self._options = deepcopy(dict(self._home_config.options))

        hint = ""
        if fees_missing(self._home_config.options, self._home_config.price_basis):
            texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
            hint = texts[f"component.{DOMAIN}.selector.fees.options.missing"]

        return self.async_show_menu(
            step_id="reconfigure",
            description_placeholders={"fees_hint": hint},
            menu_options=[
                "general_settings",
                "display_settings",
                "price_components",
                "feed_in",
                *(["price_forecast"] if self._home_config.forecast_zone else []),
                *(["wind_sun"] if self._home_config.wind_sun_region(self.hass.config.country) else []),
                "current_interval_price_rating",
                "price_level",
                "volatility",
                "best_price",
                "peak_price",
                "price_trend",
                "chart_data_export",
                "change_source",
                "reset_to_defaults",
                "finish",
            ],
        )

    async def async_step_change_source(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Let the user choose the home of another source to move to."""
        placeholders = {"provider": self._home_config.source_name(self.hass.config.language), "homes": "", "note": ""}
        errors: dict[str, str] = {}
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})

        if user_input is None or not self._targets:
            targets, notes = await async_list_targets(self.hass, self._get_entry())
            if not targets:
                return self.async_abort(
                    reason="no_other_source",
                    description_placeholders=placeholders | {"details": format_no_target(notes, texts)},
                )
            self._targets = {target.key: target for target in targets}
            failed = format_sources([note for note in notes if note.failed], texts)
            self._targets_note = "".join(f"\n{line}" for line in ["", *failed]) if failed else ""
        placeholders["note"] = self._targets_note

        if user_input is not None:
            if (target := self._targets.get(user_input[CONF_SOURCE_HOME])) is None:
                return self.async_abort(reason="source_change_failed", description_placeholders=placeholders)
            if error := get_home_error(target.home):
                errors = {CONF_SOURCE_HOME: error}
                placeholders |= {
                    "provider": source_name(get_provider(target.entry), self.hass.config.language),
                    "homes": target.home.name or "",
                }
            else:
                self._target = target
                self._replaced = None
                return await self.async_step_change_source_confirm()

        options = [
            SelectOptionDict(value=key, label=f"{target.entry.title}: {home_option(target.home, note)['label']}")
            for key, target in self._targets.items()
            for note in [self._replace_note(texts, target)]
        ]
        return self.async_show_form(
            step_id="change_source",
            data_schema=get_source_home_schema(options),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _replace_note(self, texts: Mapping[str, str], target: ElectricityPricesSourceTarget) -> str:
        """Return the note on a home that choosing it would replace."""
        if target.replaces is None or target.replaces not in target.entry.subentries:
            return ""
        note = texts[f"component.{DOMAIN}.selector.move_source.options.set_up"]
        return f" {note.format(title=target.entry.subentries[target.replaces].title)}"

    async def async_step_change_source_confirm(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Say what changes with the new source, then move the home."""
        entry = self._get_entry()
        target = self._target
        assert target is not None
        placeholders = {
            "provider": self._home_config.source_name(self.hass.config.language),
            "new_provider": source_name(get_provider(target.entry), self.hass.config.language),
        }
        errors: dict[str, str] = {}
        subentry_id = self._get_reconfigure_subentry().subentry_id

        if user_input is not None:
            if reason := check_can_change(self.hass, entry, subentry_id, target):
                return self.async_abort(reason=reason, description_placeholders=placeholders)
            if target.replaces and describe_replaced(self.hass, target.entry, target.replaces).lost != (
                self._replaced and self._replaced.lost
            ):
                errors = {"base": "source_replaced_changed"}
            elif target.replaces and not user_input.get(CONF_CONFIRM_REPLACE):
                errors = {CONF_CONFIRM_REPLACE: "confirm_replace_required"}
            elif error := await async_check_prices(target):
                errors = {"base": error}
            else:
                return await self._async_move_home_or_ask_fees(target)

        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        change = describe_change(self.hass, entry, subentry_id, target)
        schema = {}
        self._replaced = None
        if target.replaces:
            if reason := check_can_change(self.hass, entry, subentry_id, target):
                return self.async_abort(reason=reason, description_placeholders=placeholders)
            self._replaced = describe_replaced(self.hass, target.entry, target.replaces)
            schema = {probatio.Required(CONF_CONFIRM_REPLACE, default=False): BooleanSelector()}
        return self.async_show_form(
            step_id="change_source_confirm",
            data_schema=probatio.Schema(schema),
            errors=errors,
            description_placeholders=placeholders
            | {
                "home": self._home_config.title,
                "changes": format_change(change, texts, entry, target, self.hass.config.language, self._replaced),
            },
        )

    async def _async_move_home_or_ask_fees(self, target: ElectricityPricesSourceTarget) -> SubentryFlowResult:
        """Move the home, after asking for fees and taxes where the new source leaves them out and none are entered."""
        options = self._home_config.options
        provider = get_provider(target.entry)
        place = target.home.as_dict(include_raw=False)
        if not fees_missing(options, provider.price_basis(country_of(place))):
            return await self._async_move_home({})
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        note = texts[f"component.{DOMAIN}.selector.fees.options.move"]
        self._fees_note = "\n\n" + note.format(new_provider=source_name(provider, self.hass.config.language))
        home = ConfigSubentryData(
            subentry_type=SUBENTRY_TYPE_HOME,
            title=self._home_config.title,
            unique_id=None,
            data={
                CONF_HOME: place,
                # The display unit of the old currency need not suit the new one
                CONF_OPTIONS: options_for_currency(
                    options, get_home_currency(self._get_entry(), self._home_config), target.currency
                ),
            },
        )
        return await self._async_ask_fees(provider, [home])

    async def _async_move_home(self, options: Mapping[str, Any]) -> SubentryFlowResult:
        """Move the home to the chosen source, with the given options on top of its own."""
        entry = self._get_entry()
        target = self._target
        assert target is not None
        placeholders = {
            "provider": self._home_config.source_name(self.hass.config.language),
            "new_provider": source_name(get_provider(target.entry), self.hass.config.language),
        }
        subentry_id = self._get_reconfigure_subentry().subentry_id
        answers = {
            key: options[key]
            for key in (CONF_PRICE_COMPONENTS, CONF_HOURLY_BILLING, CONF_FEES_ANSWER)
            if key in options
        }
        reason = await async_change_source(self.hass, entry, subentry_id, target, answers, self._replaced)
        return self.async_abort(reason=reason or "source_changed", description_placeholders=placeholders)

    async def async_step_reset_to_defaults(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Reset all settings to factory defaults."""
        if user_input is not None:
            # Check if user confirmed the reset
            if user_input.get("confirm_reset", False):
                # Completely replace options with fresh defaults (factory reset)
                contract = {
                    key: self._options[key]
                    for key in (
                        CONF_PRICE_COMPONENTS,
                        CONF_HOURLY_BILLING,
                        CONF_FEES_ANSWER,
                        CONF_FEED_IN,
                        CONF_PRICE_FORECAST,
                        CONF_WIND_SUN,
                    )
                    if key in self._options
                }
                self._options = get_default_options(get_home_currency(self._get_entry(), self._home_config))
                # What a contract costs is no preference that could have a default
                self._options.update(contract)

                # Force save the new options
                self._save_options_if_changed()

                ElectricityPricesLogAdapter(_LOGGER, build_log_prefix(self._home_config.key, None)).info(
                    "Factory reset performed - all settings restored to defaults"
                )

                # Show success message and return to menu
                return self.async_abort(reason="reset_successful")

            # User didn't check the box - they want to cancel
            # Show info message (not error) and return to menu
            return self.async_abort(reason="reset_cancelled")

        # Show confirmation form with checkbox
        return self.async_show_form(
            step_id="reset_to_defaults",
            data_schema=get_reset_to_defaults_schema(),
        )

    async def async_step_finish(self, _user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Close the menu."""
        # Use empty reason to close without any message
        return self.async_abort(reason="finished")

    async def async_step_price_components(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Set what the household pays that the price of the source does not contain."""
        display_factor = get_display_unit_factor(self._home_config)
        currency = get_home_currency(self._get_entry(), self._home_config)
        price_unit = get_display_unit_string(self._home_config, currency)
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        page = price_components_page(
            self._options,
            self._home_config.price_basis,
            self._home_config.country,
            currency,
            texts,
            user_input,
            with_switch=lacks_fees(self._home_config.price_basis),
        )
        if page.saved is not None:
            self._options.update(page.saved)
            self._save_options_if_changed()
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="price_components",
            data_schema=page.schema,
            errors=page.errors,
            description_placeholders=page.placeholders
            | {
                "provider": self._home_config.source_name(self.hass.config.language),
                "example": self._price_example(display_factor, price_unit, texts),
            },
        )

    async def async_step_feed_in(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Set what the household gets for feeding into the grid."""
        has_exchange_price = self._home_config.price_basis.has_exchange_price
        display_factor = get_display_unit_factor(self._home_config)
        price_unit = get_display_unit_string(self._home_config, get_home_currency(self._get_entry(), self._home_config))
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        errors: dict[str, str] = {}

        stored = self._options.get(CONF_FEED_IN)
        if stored is None:
            stored = {
                "components": get_feed_in_template(self._home_config.country, has_exchange_price=has_exchange_price)
            }
        entered = to_form(stored["components"], display_factor, texts, FEED_IN_KINDS_LABELS)

        if user_input is not None:
            entered = user_input.get(CONF_COMPONENTS) or []
            components = from_form(entered, display_factor, texts, stored["components"], FEED_IN_KINDS_LABELS)
            stored = {**user_input, "components": components}
            error = validate_price_components(components)
            if not error and stored["enabled"]:
                if not has_exchange_price and not has_fixed_price(components):
                    error = "missing_fixed_price"
                elif has_empty_fixed_price(components):
                    error = "empty_fixed_price"
            if error:
                errors["base"] = error
            else:
                self._options[CONF_FEED_IN] = stored
                self._save_options_if_changed()
                return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="feed_in",
            data_schema=get_feed_in_schema(stored, entered, has_exchange_price=has_exchange_price, texts=texts),
            errors=errors,
            description_placeholders={
                "unit": price_unit,
                "start": texts[
                    f"component.{DOMAIN}.selector.feed_in_start.options.{'exchange' if has_exchange_price else 'fixed'}"
                ],
                "example": self._feed_in_example(display_factor, price_unit),
            },
        )

    async def async_step_price_forecast(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Turn the price forecast on or off, and say which server to ask."""
        stored = self._options.get(CONF_PRICE_FORECAST) or {}
        server = stored.get(CONF_FORECAST_SERVER) or FORECAST_SOURCE.default_server
        enabled = bool(stored.get("enabled"))
        errors: dict[str, str] = {}

        if user_input is not None:
            enabled = user_input["enabled"]
            server = user_input.get(CONF_FORECAST_SERVER) or FORECAST_SOURCE.default_server
            try:
                address = normalize_server_url(server)
            except ValueError:
                errors[CONF_FORECAST_SERVER] = "invalid_server_url"
            else:
                self._options[CONF_PRICE_FORECAST] = {"enabled": enabled}
                # The default is not stored, so that a home follows it should it ever move
                if address != normalize_server_url(FORECAST_SOURCE.default_server):
                    self._options[CONF_PRICE_FORECAST][CONF_FORECAST_SERVER] = address
                self._save_options_if_changed()
                return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="price_forecast",
            data_schema=get_price_forecast_schema(enabled=enabled, server=server),
            errors=errors,
            description_placeholders={
                "source": FORECAST_SOURCE.name,
                "default_server": FORECAST_SOURCE.default_server,
                "project_url": FORECAST_SOURCE.url,
            },
        )

    async def async_step_wind_sun(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Turn the forecast of wind and sun on or off."""
        if user_input is not None:
            self._options[CONF_WIND_SUN] = {"enabled": user_input["enabled"]}
            self._save_options_if_changed()
            return await self.async_step_reconfigure()

        enabled = bool((self._options.get(CONF_WIND_SUN) or {}).get("enabled"))
        return self.async_show_form(
            step_id="wind_sun",
            data_schema=probatio.Schema({probatio.Required("enabled", default=enabled): BooleanSelector()}),
        )

    def _feed_in_example(self, display_factor: int, price_unit: str) -> str:
        """Return the feed-in price right now with the saved settings."""
        model = self._home_config.feed_in_model
        current = self._current_interval(hourly=model.hourly) if model else None
        if model is None or current is None:
            return "–"
        moment, _, exchange_price = current
        price = model.price(moment, exchange_price if self._home_config.price_basis.has_exchange_price else None)
        return "–" if price is None else f"**{round(price * display_factor, 2):g} {price_unit}**"

    def _price_example(self, display_factor: int, price_unit: str, texts: Mapping[str, str]) -> str:
        """Return how the saved components make up the price right now, one line each."""
        current = self._current_interval(hourly=self._home_config.bills_hourly)
        if current is None:
            return "–"
        moment, source_price, exchange_price = current
        parts = self._home_config.price_model.parts(
            moment, source_price, exchange_price if self._home_config.price_basis.has_exchange_price else None
        )
        lines = [
            f"{(part.name or kind_label(texts, part.kind)) if part else self._home_config.source_name(self.hass.config.language)}: "
            f"{round(amount * display_factor, 2):g} {price_unit}"
            for part, amount in parts
        ]
        total = round(sum(amount for _, amount in parts) * display_factor, 2)
        return "\n".join(f"- {line}" for line in (*lines, f"**= {total:g} {price_unit}**"))

    def _current_interval(self, *, hourly: bool) -> tuple[datetime, float, float | None] | None:
        """Return the current moment in the time of the home, and what the source said about it or its clock hour."""
        loaded = getattr(self._get_entry(), "runtime_data", None)
        home = loaded.homes.get(self._home_config.subentry_id) if loaded else None
        now = dt_util.now()
        sources = {}
        for interval in (home.coordinator.data or {}).get("priceInfo", []) if home else []:
            starts_at = interval["startsAt"]
            start = datetime.fromisoformat(starts_at) if isinstance(starts_at, str) else starts_at
            sources[start.astimezone(UTC)] = interval.get("source") or interval
        if hourly:
            source = average_hours(sources).get(clock_hour_key(now))
        else:
            source = next(
                (each for start, each in sources.items() if start <= now < start + timedelta(minutes=15)), None
            )
        if source is None:
            return None
        return now.astimezone(self._home_config.time_zone), source["total"], source.get("energy")

    async def async_step_general_settings(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure general settings."""
        if user_input is not None:
            # Update options with new values
            self._options.update(user_input)
            # Save options only if changed (triggers listeners automatically)
            self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="general_settings",
            data_schema=get_options_init_schema(self._home_config.options),
            description_placeholders={
                "account_name": self._get_entry().data[CONF_ACCOUNT_NAME],
            },
        )

    async def async_step_display_settings(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure currency display settings."""
        currency_code = get_home_currency(self._get_entry(), self._home_config)

        if user_input is not None:
            # Detect currency display mode change before saving
            old_mode = self._home_config.options.get(CONF_CURRENCY_DISPLAY_MODE)
            new_mode = user_input.get(CONF_CURRENCY_DISPLAY_MODE)

            # Update options with new values
            self._options.update(user_input)
            self._save_options_if_changed()

            # Notify user of currency display mode change via Repairs
            if old_mode is not None and new_mode is not None and old_mode != new_mode:
                issue_id = f"currency_display_mode_changed_{self._get_entry().entry_id}_{self._home_config.subentry_id}"
                # delete + create resets dismissed_version so the issue is always visible
                # for a new mode change, even if a previous instance was dismissed.
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    issue_id,
                    config_entry_id=self._get_entry().entry_id,
                    config_subentry_id=self._home_config.subentry_id,
                    is_fixable=True,  # A notice to confirm (see repairs.py)
                    is_persistent=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="currency_display_mode_changed",
                    translation_placeholders={
                        "home_name": self._home_config.title,
                    },
                )

            # Return to menu for more changes
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="display_settings",
            data_schema=get_display_settings_schema(self._home_config.options, currency_code),
        )

    async def async_step_current_interval_price_rating(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Configure price rating thresholds."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Schema is now flattened - fields come directly in user_input
            # But we still need to store them in nested structure for coordinator

            # Validate low price rating threshold
            if CONF_PRICE_RATING_THRESHOLD_LOW in user_input and not validate_price_rating_threshold_low(
                user_input[CONF_PRICE_RATING_THRESHOLD_LOW]
            ):
                errors[CONF_PRICE_RATING_THRESHOLD_LOW] = "invalid_price_rating_low"

            # Validate high price rating threshold
            if CONF_PRICE_RATING_THRESHOLD_HIGH in user_input and not validate_price_rating_threshold_high(
                user_input[CONF_PRICE_RATING_THRESHOLD_HIGH]
            ):
                errors[CONF_PRICE_RATING_THRESHOLD_HIGH] = "invalid_price_rating_high"

            # Cross-validate both thresholds together (LOW must be < HIGH)
            if not errors:
                # Get current values directly from options (now flat)
                low_val = user_input.get(
                    CONF_PRICE_RATING_THRESHOLD_LOW, self._options.get(CONF_PRICE_RATING_THRESHOLD_LOW, -10)
                )
                high_val = user_input.get(
                    CONF_PRICE_RATING_THRESHOLD_HIGH, self._options.get(CONF_PRICE_RATING_THRESHOLD_HIGH, 10)
                )
                if not validate_price_rating_thresholds(low_val, high_val):
                    # This should never happen given the range constraints, but add error for safety
                    errors["base"] = "invalid_price_rating_thresholds"

            if not errors:
                # Store flat data directly in options (no section wrapping)
                self._options.update(user_input)
                self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="current_interval_price_rating",
            data_schema=get_price_rating_schema(self._home_config.options),
            errors=errors,
            description_placeholders=self._get_entity_warning_placeholders("current_interval_price_rating"),
        )

    async def async_step_price_level(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure the gap tolerance of the price level the source sends."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # No validation needed - slider constraints ensure valid range
            # Store flat data directly in options
            self._options.update(user_input)
            self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="price_level",
            data_schema=get_price_level_schema(self._home_config.options),
            errors=errors,
            description_placeholders=self._get_entity_warning_placeholders("price_level"),
        )

    async def async_step_best_price(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure best price period settings."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Extract settings from sections
            period_settings = user_input.get("period_settings", {})
            flexibility_settings = user_input.get("flexibility_settings", {})
            relaxation_settings = user_input.get("relaxation_and_target_periods", {})

            # Validate period length
            if CONF_BEST_PRICE_MIN_PERIOD_LENGTH in period_settings and not validate_period_length(
                period_settings[CONF_BEST_PRICE_MIN_PERIOD_LENGTH]
            ):
                errors[CONF_BEST_PRICE_MIN_PERIOD_LENGTH] = "invalid_period_length"

            # Validate flex percentage
            if CONF_BEST_PRICE_FLEX in flexibility_settings and not validate_flex_percentage(
                flexibility_settings[CONF_BEST_PRICE_FLEX]
            ):
                errors[CONF_BEST_PRICE_FLEX] = "invalid_flex"

            # Validate distance from average (Best Price uses negative values)
            if (
                CONF_BEST_PRICE_MIN_DISTANCE_FROM_AVG in flexibility_settings
                and not validate_best_price_distance_percentage(
                    flexibility_settings[CONF_BEST_PRICE_MIN_DISTANCE_FROM_AVG]
                )
            ):
                errors[CONF_BEST_PRICE_MIN_DISTANCE_FROM_AVG] = "invalid_best_price_distance"

            # Validate minimum periods count
            if CONF_MIN_PERIODS_BEST in relaxation_settings and not validate_min_periods(
                relaxation_settings[CONF_MIN_PERIODS_BEST]
            ):
                errors[CONF_MIN_PERIODS_BEST] = "invalid_min_periods"

            # Validate gap count
            if CONF_BEST_PRICE_MAX_LEVEL_GAP_COUNT in period_settings and not validate_gap_count(
                period_settings[CONF_BEST_PRICE_MAX_LEVEL_GAP_COUNT]
            ):
                errors[CONF_BEST_PRICE_MAX_LEVEL_GAP_COUNT] = "invalid_gap_count"

            # Validate relaxation attempts
            if CONF_RELAXATION_ATTEMPTS_BEST in relaxation_settings and not validate_relaxation_attempts(
                relaxation_settings[CONF_RELAXATION_ATTEMPTS_BEST]
            ):
                errors[CONF_RELAXATION_ATTEMPTS_BEST] = "invalid_relaxation_attempts"

            if not errors:
                # Merge section data into options
                self._merge_section_data(user_input)
                self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        overrides = self._get_active_overrides()
        placeholders = self._get_entity_warning_placeholders("best_price")
        placeholders.update(self._get_override_warning_placeholder("best_price", overrides))

        # Load translations for override warnings only when overrides are active
        override_translations = await self._get_override_translations() if overrides else {}

        return self.async_show_form(
            step_id="best_price",
            data_schema=get_best_price_schema(
                self._home_config.options,
                overrides=overrides,
                translations=override_translations,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_peak_price(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure peak price period settings."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Extract settings from sections
            period_settings = user_input.get("period_settings", {})
            flexibility_settings = user_input.get("flexibility_settings", {})
            relaxation_settings = user_input.get("relaxation_and_target_periods", {})

            # Validate period length
            if CONF_PEAK_PRICE_MIN_PERIOD_LENGTH in period_settings and not validate_period_length(
                period_settings[CONF_PEAK_PRICE_MIN_PERIOD_LENGTH]
            ):
                errors[CONF_PEAK_PRICE_MIN_PERIOD_LENGTH] = "invalid_period_length"

            # Validate flex percentage (peak uses negative values)
            if CONF_PEAK_PRICE_FLEX in flexibility_settings and not validate_flex_percentage(
                flexibility_settings[CONF_PEAK_PRICE_FLEX]
            ):
                errors[CONF_PEAK_PRICE_FLEX] = "invalid_flex"

            # Validate distance from average (Peak Price uses positive values)
            if CONF_PEAK_PRICE_MIN_DISTANCE_FROM_AVG in flexibility_settings and not validate_distance_percentage(
                flexibility_settings[CONF_PEAK_PRICE_MIN_DISTANCE_FROM_AVG]
            ):
                errors[CONF_PEAK_PRICE_MIN_DISTANCE_FROM_AVG] = "invalid_peak_price_distance"

            # Validate minimum periods count
            if CONF_MIN_PERIODS_PEAK in relaxation_settings and not validate_min_periods(
                relaxation_settings[CONF_MIN_PERIODS_PEAK]
            ):
                errors[CONF_MIN_PERIODS_PEAK] = "invalid_min_periods"

            # Validate gap count
            if CONF_PEAK_PRICE_MAX_LEVEL_GAP_COUNT in period_settings and not validate_gap_count(
                period_settings[CONF_PEAK_PRICE_MAX_LEVEL_GAP_COUNT]
            ):
                errors[CONF_PEAK_PRICE_MAX_LEVEL_GAP_COUNT] = "invalid_gap_count"

            # Validate relaxation attempts
            if CONF_RELAXATION_ATTEMPTS_PEAK in relaxation_settings and not validate_relaxation_attempts(
                relaxation_settings[CONF_RELAXATION_ATTEMPTS_PEAK]
            ):
                errors[CONF_RELAXATION_ATTEMPTS_PEAK] = "invalid_relaxation_attempts"

            if not errors:
                # Merge section data into options
                self._merge_section_data(user_input)
                self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        overrides = self._get_active_overrides()
        placeholders = self._get_entity_warning_placeholders("peak_price")
        placeholders.update(self._get_override_warning_placeholder("peak_price", overrides))

        # Load translations for override warnings only when overrides are active
        override_translations = await self._get_override_translations() if overrides else {}

        return self.async_show_form(
            step_id="peak_price",
            data_schema=get_peak_price_schema(
                self._home_config.options,
                overrides=overrides,
                translations=override_translations,
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_price_trend(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure price trend thresholds."""
        errors: dict[str, str] = {}

        # Get display factor for currency conversion
        display_factor = get_display_unit_factor(self._home_config)

        if user_input is not None:
            # Schema is now flattened - fields come directly in user_input
            # Store them flat in options (no nested structure)

            # Validate rising trend threshold
            if CONF_PRICE_TREND_THRESHOLD_RISING in user_input and not validate_price_trend_rising(
                user_input[CONF_PRICE_TREND_THRESHOLD_RISING]
            ):
                errors[CONF_PRICE_TREND_THRESHOLD_RISING] = "invalid_price_trend_rising"

            # Validate falling trend threshold
            if CONF_PRICE_TREND_THRESHOLD_FALLING in user_input and not validate_price_trend_falling(
                user_input[CONF_PRICE_TREND_THRESHOLD_FALLING]
            ):
                errors[CONF_PRICE_TREND_THRESHOLD_FALLING] = "invalid_price_trend_falling"

            # Validate strongly rising trend threshold
            if CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING in user_input and not validate_price_trend_strongly_rising(
                user_input[CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING]
            ):
                errors[CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING] = "invalid_price_trend_strongly_rising"

            # Validate strongly falling trend threshold
            if CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING in user_input and not validate_price_trend_strongly_falling(
                user_input[CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING]
            ):
                errors[CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING] = "invalid_price_trend_strongly_falling"

            # Cross-validation: Ensure rising < strongly_rising and falling > strongly_falling
            if not errors:
                rising = user_input.get(CONF_PRICE_TREND_THRESHOLD_RISING)
                strongly_rising = user_input.get(CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING)
                falling = user_input.get(CONF_PRICE_TREND_THRESHOLD_FALLING)
                strongly_falling = user_input.get(CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING)

                if rising is not None and strongly_rising is not None and rising >= strongly_rising:
                    errors[CONF_PRICE_TREND_THRESHOLD_STRONGLY_RISING] = (
                        "invalid_trend_strongly_rising_less_than_rising"
                    )
                if falling is not None and strongly_falling is not None and falling <= strongly_falling:
                    errors[CONF_PRICE_TREND_THRESHOLD_STRONGLY_FALLING] = (
                        "invalid_trend_strongly_falling_greater_than_falling"
                    )

            if not errors:
                # Convert min_price_change values from display unit to base currency for storage
                # (dividing by 1 is a no-op for base currency mode)
                user_input[CONF_PRICE_TREND_MIN_PRICE_CHANGE] = round(
                    user_input[CONF_PRICE_TREND_MIN_PRICE_CHANGE] / display_factor, 6
                )
                user_input[CONF_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY] = round(
                    user_input[CONF_PRICE_TREND_MIN_PRICE_CHANGE_STRONGLY] / display_factor, 6
                )

                # Store flat data directly in options (no section wrapping)
                self._options.update(user_input)
                self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        price_unit = get_display_unit_string(self._home_config, get_home_currency(self._get_entry(), self._home_config))

        return self.async_show_form(
            step_id="price_trend",
            data_schema=get_price_trend_schema(
                self._home_config.options,
                display_factor=display_factor,
                price_unit=price_unit,
            ),
            errors=errors,
            description_placeholders=self._get_entity_warning_placeholders("price_trend"),
        )

    async def async_step_chart_data_export(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Info page for chart data export sensor."""
        if user_input is not None:
            # No changes to save - just return to menu
            return await self.async_step_reconfigure()

        # Check if the chart data export sensor is enabled
        is_enabled = check_chart_data_export_enabled(self.hass, self._home_config.subentry_id)

        # Show info-only form with status-dependent description
        return self.async_show_form(
            step_id="chart_data_export",
            data_schema=get_chart_data_export_schema(),
            description_placeholders={
                "sensor_status_info": await self._get_chart_export_status_info(is_enabled=is_enabled),
            },
        )

    async def _get_chart_export_status_info(self, *, is_enabled: bool) -> str:
        """Get the status info block for chart data export sensor."""
        key = "chart_data_export_status_enabled" if is_enabled else "chart_data_export_status_disabled"
        language = self.hass.config.language or "en"
        await async_load_translations(self.hass, language)
        return get_translation(["common", key], language) or ""

    async def async_step_volatility(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure volatility thresholds and period filtering."""
        errors: dict[str, str] = {}

        if user_input is not None:
            # Schema is now flattened - fields come directly in user_input

            # Validate moderate volatility threshold
            if CONF_VOLATILITY_THRESHOLD_MODERATE in user_input and not validate_volatility_threshold_moderate(
                user_input[CONF_VOLATILITY_THRESHOLD_MODERATE]
            ):
                errors[CONF_VOLATILITY_THRESHOLD_MODERATE] = "invalid_volatility_threshold_moderate"

            # Validate high volatility threshold
            if CONF_VOLATILITY_THRESHOLD_HIGH in user_input and not validate_volatility_threshold_high(
                user_input[CONF_VOLATILITY_THRESHOLD_HIGH]
            ):
                errors[CONF_VOLATILITY_THRESHOLD_HIGH] = "invalid_volatility_threshold_high"

            # Validate very high volatility threshold
            if CONF_VOLATILITY_THRESHOLD_VERY_HIGH in user_input and not validate_volatility_threshold_very_high(
                user_input[CONF_VOLATILITY_THRESHOLD_VERY_HIGH]
            ):
                errors[CONF_VOLATILITY_THRESHOLD_VERY_HIGH] = "invalid_volatility_threshold_very_high"

            # Cross-validation: Ensure MODERATE < HIGH < VERY_HIGH
            if not errors:
                # Get current values directly from options (now flat)
                moderate = user_input.get(
                    CONF_VOLATILITY_THRESHOLD_MODERATE,
                    self._options.get(CONF_VOLATILITY_THRESHOLD_MODERATE, DEFAULT_VOLATILITY_THRESHOLD_MODERATE),
                )
                high = user_input.get(
                    CONF_VOLATILITY_THRESHOLD_HIGH,
                    self._options.get(CONF_VOLATILITY_THRESHOLD_HIGH, DEFAULT_VOLATILITY_THRESHOLD_HIGH),
                )
                very_high = user_input.get(
                    CONF_VOLATILITY_THRESHOLD_VERY_HIGH,
                    self._options.get(CONF_VOLATILITY_THRESHOLD_VERY_HIGH, DEFAULT_VOLATILITY_THRESHOLD_VERY_HIGH),
                )

                if not validate_volatility_thresholds(moderate, high, very_high):
                    errors["base"] = "invalid_volatility_thresholds"

            if not errors:
                # Store flat data directly in options (no section wrapping)
                self._options.update(user_input)
                self._save_options_if_changed()
            # Return to menu for more changes
            return await self.async_step_reconfigure()

        return self.async_show_form(
            step_id="volatility",
            data_schema=get_volatility_schema(self._home_config.options),
            errors=errors,
            description_placeholders=self._get_entity_warning_placeholders("volatility"),
        )
