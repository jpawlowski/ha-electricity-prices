"""Subentry flow for electricity_prices: add a battery of a home, or change its settings."""

from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal

import probatio

from custom_components.electricity_prices.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_FEED_IN,
    CONF_CHARGE_POWER,
    CONF_CONSUMPTION,
    CONF_DISCHARGE_POWER,
    CONF_EFFICIENCY,
    CONF_ENERGY_DASHBOARD,
    CONF_GRID_CHARGING,
    CONF_MIN_ADVANTAGE,
    CONF_OPTIONS,
    CONF_RESERVE_SOC,
    CONF_SOC_ENTITY,
    CONF_TARGET_SOC,
    DEFAULT_CONSUMPTION,
    DEFAULT_EFFICIENCY,
    DEFAULT_RESERVE_SOC,
    DEFAULT_TARGET_SOC,
    get_display_unit_factor,
    get_display_unit_string,
)
from custom_components.electricity_prices.coordinator.dashboard_suggestions import (
    ElectricityPricesBatterySuggestion,
    async_suggest_battery,
)
from custom_components.electricity_prices.coordinator.household import async_get_household
from custom_components.electricity_prices.logic.household import Origin
from custom_components.electricity_prices.utils.battery_config import default_min_advantage, iter_batteries
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import (
    home_config_of_view,
    home_reference,
    iter_home_configs,
    release_energy_dashboard,
    several_homes,
    uses_energy_dashboard,
)
from custom_components.electricity_prices.utils.translations import async_load_translations, get_translation
from homeassistant.config_entries import ConfigSubentryFlow, SubentryFlowResult
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)
from homeassistant.util import dt as dt_util

from .language import ElectricityPricesDialogLanguage

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig

CONF_HOME_SUBENTRY = "home"
SECTION_ADVANCED = "advanced"


def _number(minimum: float, maximum: float, unit: str, step: float | Literal["any"] = 1) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=minimum, max=maximum, step=step, unit_of_measurement=unit, mode=NumberSelectorMode.BOX)
    )


def _fields() -> dict[Any, Any]:
    """Return what setup and settings both ask for."""
    return {
        probatio.Required(CONF_SOC_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=["sensor", "number", "input_number"])
        ),
        probatio.Required(CONF_BATTERY_CAPACITY): _number(0.1, 1000, "kWh", 0.01),
        probatio.Required(CONF_CHARGE_POWER): _number(50, 100000, "W"),
        probatio.Required(CONF_DISCHARGE_POWER): _number(50, 100000, "W"),
        probatio.Required(CONF_GRID_CHARGING, default=False): BooleanSelector(),
        probatio.Required(CONF_BATTERY_FEED_IN, default=False): BooleanSelector(),
    }


def _suggested_values(suggestion: ElectricityPricesBatterySuggestion) -> dict[str, Any]:
    """Return what the Energy dashboard knows of the fields, without those it does not."""
    values = {
        CONF_SOC_ENTITY: suggestion.soc_entity,
        CONF_BATTERY_CAPACITY: suggestion.capacity_kwh,
        CONF_CHARGE_POWER: suggestion.charge_power_w,
        CONF_DISCHARGE_POWER: suggestion.discharge_power_w,
    }
    return {field: value for field, value in values.items() if value is not None}


class ElectricityPricesBatteryFlowHandler(ElectricityPricesDialogLanguage, ConfigSubentryFlow):
    """Add a battery, or change the settings of one."""

    def __init__(self) -> None:
        """Start without a home."""
        self._home: ElectricityPricesHomeConfig | None = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask for the home first where there are several, as the next page starts from what is set for it."""
        entry = self._get_entry()
        homes = list(iter_home_configs(entry))
        taken = {home.subentry_id for battery in iter_batteries(entry) if (home := home_config_of_view(entry, battery))}
        free = {home.subentry_id: home for home in homes if home.subentry_id not in taken}
        if not free:
            return self.async_abort(reason="battery_no_home" if not homes else "battery_exists")
        if len(homes) == 1:
            self._home = homes[0]
        elif user_input is not None:
            self._home = free.get(user_input[CONF_HOME_SUBENTRY])
        if self._home is not None:
            return await self.async_step_battery()

        options = [SelectOptionDict(value=home.subentry_id, label=home.title) for home in free.values()]
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_HOME_SUBENTRY, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_battery(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Ask for the battery on one page."""
        entry = self._get_entry()
        home = self._home
        if home is None or home.subentry_id not in entry.subentries:
            return self.async_abort(reason="battery_no_home")

        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._check_soc(user_input[CONF_SOC_ENTITY])
            if not errors:
                data = dict(user_input)
                # Said once, so that a further home does not take it away from this one
                self._set_uses_dashboard(home, data.pop(CONF_ENERGY_DASHBOARD, True))
                return self.async_create_entry(
                    title=await self._async_title(home, several=len(list(iter_home_configs(entry))) > 1),
                    data={**home_reference(home.home_id, home.key), **data},
                )

        schema = _fields()
        uses_dashboard = uses_energy_dashboard(self.hass, home)
        if several_homes(self.hass):
            schema[probatio.Required(CONF_ENERGY_DASHBOARD, default=uses_dashboard)] = BooleanSelector()
        # The battery of another house is none of this home's business
        suggested: dict[str, Any] = {}
        if uses_dashboard and user_input is None:
            suggested = _suggested_values(await async_suggest_battery(self.hass))
        return self.async_show_form(
            step_id="battery",
            data_schema=self.add_suggested_values_to_schema(probatio.Schema(schema), user_input or suggested),
            errors=errors,
            description_placeholders={"dashboard": await self._async_describe_dashboard(suggested)},
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change the settings of a battery."""
        entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        if (home := home_config_of_view(entry, subentry)) is None:
            return self.async_abort(reason="battery_no_home")
        currency = get_home_currency(entry, home)
        factor = get_display_unit_factor(home)
        default_advantage = default_min_advantage(currency)
        data = subentry.data

        errors: dict[str, str] = {}
        if user_input is not None:
            answers = dict(user_input)
            answer = answers.pop(CONF_ENERGY_DASHBOARD, None)
            advanced = dict(answers.pop(SECTION_ADVANCED))
            errors = self._check_soc(answers[CONF_SOC_ENTITY])
            if advanced[CONF_TARGET_SOC] <= advanced[CONF_RESERVE_SOC]:
                errors["base"] = "battery_target_below_reserve"
            if not errors:
                # Stored in the currency, and only where it differs, so that another currency gets its own
                advantage = advanced.pop(CONF_MIN_ADVANTAGE) / factor
                if abs(advantage - default_advantage) > 1e-9:
                    advanced[CONF_MIN_ADVANTAGE] = round(advantage, 6)
                if answer is not None:
                    self._set_uses_dashboard(home, answer)
                kept = {name: value for name, value in data.items() if name != CONF_MIN_ADVANTAGE}
                return self.async_update_and_abort(entry, subentry, data={**kept, **answers, **advanced})

        schema = _fields()
        if several_homes(self.hass):
            current = uses_energy_dashboard(self.hass, home)
            schema[probatio.Required(CONF_ENERGY_DASHBOARD, default=current)] = BooleanSelector()
        unit = get_display_unit_string(home, currency)
        advanced_schema = probatio.Schema(
            {
                probatio.Required(CONF_RESERVE_SOC, default=data.get(CONF_RESERVE_SOC, DEFAULT_RESERVE_SOC)): _number(
                    0, 100, "%"
                ),
                probatio.Required(CONF_TARGET_SOC, default=data.get(CONF_TARGET_SOC, DEFAULT_TARGET_SOC)): _number(
                    0, 100, "%"
                ),
                probatio.Required(CONF_EFFICIENCY, default=data.get(CONF_EFFICIENCY, DEFAULT_EFFICIENCY)): _number(
                    40, 100, "%"
                ),
                probatio.Required(
                    CONF_MIN_ADVANTAGE, default=round(data.get(CONF_MIN_ADVANTAGE, default_advantage) * factor, 4)
                ): _number(0, 100000, unit, "any"),
                probatio.Required(CONF_CONSUMPTION, default=data.get(CONF_CONSUMPTION, DEFAULT_CONSUMPTION)): _number(
                    10, 100000, "W"
                ),
            }
        )
        schema[probatio.Required(SECTION_ADVANCED)] = section(advanced_schema, {"collapsed": True})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(probatio.Schema(schema), user_input or dict(data)),
            errors=errors,
            description_placeholders={"dashboard": await self._async_describe_dashboard()},
        )

    def _set_uses_dashboard(self, home: ElectricityPricesHomeConfig, answer: bool) -> None:
        """Note with the home whether the Energy dashboard describes it."""
        entry = self._get_entry()
        subentry = entry.subentries[home.subentry_id]
        options = {**subentry.data[CONF_OPTIONS], CONF_ENERGY_DASHBOARD: answer}
        self.hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, CONF_OPTIONS: options})
        if answer:
            release_energy_dashboard(self.hass, home.subentry_id)

    def _check_soc(self, entity_id: str) -> dict[str, str]:
        """Return what is wrong with the entity of the state of charge."""
        if (state := self.hass.states.get(entity_id)) is None:
            return {CONF_SOC_ENTITY: "battery_soc_missing"}
        if state.attributes.get("unit_of_measurement") != "%":
            return {CONF_SOC_ENTITY: "battery_soc_not_percent"}
        return {}

    async def _async_title(self, home: ElectricityPricesHomeConfig, *, several: bool) -> str:
        language = self.hass.config.language or "en"
        await async_load_translations(self.hass, language)
        name = get_translation(["battery", "device_name"], language) or "Battery"
        return f"{name} {home.title}" if several else name

    async def _async_describe_dashboard(self, suggested: Mapping[str, Any] | None = None) -> str:
        """Return what the Energy dashboard tells about the house, what it lacks and what it filled in."""
        language = self._language
        await async_load_translations(self.hass, language)
        household = await async_get_household(self.hass).async_get(
            dt_util.utcnow() + timedelta(days=1), has_battery=True
        )

        def text(key: str) -> str:
            return get_translation(["battery", "dashboard", key], language) or key

        found = [
            text(key)
            for key, origin, wanted in (
                ("consumption", household.consumption.origin, Origin.MEASURED),
                ("sun", household.sun.origin, Origin.FORECAST),
            )
            if origin is wanted
        ]
        lines = [text("found").format(parts=", ".join(found)) if found else text("nothing")]
        lines += [f"- {text(kind)}" for kind in dict.fromkeys(problem.kind.value for problem in household.problems)]
        if suggested:
            lines += ["", text("prefilled")]
        if suggested and {CONF_CHARGE_POWER, CONF_DISCHARGE_POWER} & suggested.keys():
            lines[-1] += f" {text('measured_power')}"
        return "\n".join(lines)
