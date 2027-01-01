"""
The steps of the price source "Exchange prices": the zone, the services that have it, and what each of them needs.

The steps of the services set the source up and change it later. A service that needs something has a step of its own, with its
own texts: `service_<key>` in the setup, `reconfigure_<key>` later and `reauth_<key>` for a rejected token.
"""

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any, cast

from custom_components.electricity_prices.api import CONF_SERVICES, EXCHANGE_SERVICES, ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import CONF_ACCOUNT_ID, CONF_ACCOUNT_NAME, CONF_PROVIDER, DOMAIN
from custom_components.electricity_prices.coordinator.repairs import rejected_issue_id
from custom_components.electricity_prices.utils.home_config import iter_home_configs
from custom_components.electricity_prices.utils.providers import source_name, zone_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_translations

from .language import ElectricityPricesDialogLanguage
from .schemas import CONF_CONFIRM, CONF_SERVICE_SLOT, get_credentials_schema, get_services_schema
from .validators import async_check_service

if TYPE_CHECKING:
    from collections.abc import Callable

    from custom_components.electricity_prices.api import ElectricityPricesExchangeService
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.data_entry_flow import FlowHandler

    _Base = FlowHandler[Any, Any, Any]
else:
    _Base = object

SERVICE_STEPS = ("service", "reconfigure", "reauth")
"""What the step of a service is called: the reason, then its key."""
CHECK_STEP = "check_"
"""What goes before the name of a step while its token is checked."""


class ElectricityPricesExchangeSteps(ElectricityPricesDialogLanguage):
    """
    The services of exchange prices and what each needs.

    Mixed into the config flow and the flow of a home. Each asks for the zones and says in `_async_finish_exchange()`
    what comes after.
    """

    # The zones chosen in the setup, None until then
    _zones: list[str] | None = None
    _services: list[str]
    _credentials: dict[str, Any]
    _pending: list[str]
    # "service" in the setup, "reconfigure" for an entry that exists
    _reason = "service"
    # The check of a token that is running, with what was entered, and whether the dialog shows its progress
    _check: tuple[asyncio.Task[str | None], dict[str, Any]] | None = None
    _check_shown = False

    def exchange_service_step(self, step: str) -> Callable[..., Any] | None:
        """Return the step of a service, which Home Assistant looks up by name; the check of its token is part of it."""
        reason, _, key = step.removeprefix(CHECK_STEP).partition("_")
        if reason not in SERVICE_STEPS or (service := EXCHANGE_SERVICES.get(key)) is None:
            return None
        return partial(self._async_step_service, service)

    async def async_step_exchange(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choose the services that have the zones, after asking for those where they are not chosen yet."""
        if self._zones is None:
            return await self._async_start_exchange()

        offered = ElectricityPricesExchangeProvider.services_for(self._zones)
        preselected = ElectricityPricesExchangeProvider.preselect(self._zones or self._likely_zones())
        return await self._async_step_services("exchange", offered, preselected, user_input)

    async def _async_start_exchange(self) -> Any:
        """Start a new setup with the zones; the setup has the step."""
        raise NotImplementedError

    def _likely_zones(self) -> list[str]:
        """
        Return the zones a home may be in while none is chosen, as when one is about to move here.

        Those of the country set in Home Assistant, and of the countries of the homes at other sources.
        """
        countries = {self.hass.config.country} | {
            home.country
            for entry in self.hass.config_entries.async_entries(DOMAIN, include_ignore=False)
            for home in iter_home_configs(entry)
        }
        return [code for code, zone in ZONES.items() if countries & set(zone.all_countries)]

    async def _async_step_services(
        self, step_id: str, offered: list[str], current: list[str], user_input: dict[str, Any] | None
    ) -> Any:
        """Show the services and their order, and go on to what the chosen ones need."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        slots = [CONF_SERVICE_SLOT.format(slot) for slot in range(1, len(offered) + 1)]
        if user_input is not None:
            services = [user_input[slot] for slot in slots if user_input.get(slot)]
            current = services
            if len(set(services)) != len(services):
                errors = {"base": "duplicate_service"}
            elif homes := self._uncovered(services):
                errors = {"base": "zone_not_covered"}
                placeholders["homes"] = ", ".join(homes)
            else:
                self._services = services
                self._pending = [key for key in services if self._needs_step(key)]
                return await self._async_next_service_step()

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                get_services_schema(offered), dict(zip(slots, current, strict=False))
            ),
            errors=errors,
            description_placeholders=placeholders
            | (await self._async_describe_services(offered) if step_id == "exchange" else {}),
        )

    def _uncovered(self, services: list[str]) -> list[str]:
        """Return the chosen zones that none of the services has."""
        zones = ElectricityPricesExchangeProvider.zones_of(services)
        return [zone_name(zone, self._language) for zone in self._zones or () if zone not in zones]

    async def _async_describe_services(self, offered: list[str]) -> dict[str, str]:
        """Return what the step says about the services on offer: each in a line, and which zone one lacks."""
        await async_load_translations(self.hass, self._language)
        texts = await async_get_translations(self.hass, self._language, "selector", {DOMAIN})

        def text(key: str) -> str:
            return texts[f"component.{DOMAIN}.selector.{key}"]

        zones = self._zones or self._likely_zones()
        lines = [f"- {text(f'exchange_service_info.options.{key}')}" for key in offered]
        lacking = [
            text("exchange_zone.options.missing").format(
                service=EXCHANGE_SERVICES[key].name,
                zones=", ".join(zone_name(zone, self._language) for zone in missing),
            )
            for key in offered
            if (missing := [zone for zone in zones if zone not in EXCHANGE_SERVICES[key].zones])
        ]
        only_one = "only_one_zones" if len(zones) > 1 else "only_one"
        several = "several_with_smard" if "smard" in offered else "several"
        note = text(f"exchange_note.options.{several if len(offered) > 1 else only_one}")
        return {"note": note, "services": "\n".join(lines), "lacking": "".join(f"\n\n{line}" for line in lacking)}

    def _needs_step(self, key: str) -> bool:
        """Return whether a chosen service asks for something: a token, or a tick if it is new to the entry."""
        service = EXCHANGE_SERVICES[key]
        if service.credentials:
            return True
        return service.requires_confirmation and not (
            self._reason == "reconfigure" and key in self._credentials.get(CONF_SERVICES, ())
        )

    async def _async_next_service_step(self) -> Any:
        """Go to the next service that asks for something, or finish."""
        if self._pending:
            return await self._async_step_service(EXCHANGE_SERVICES[self._pending[0]])
        data = {CONF_SERVICES: self._services} | {
            field.key: self._credentials[field.key]
            for key in self._services
            for field in EXCHANGE_SERVICES[key].credentials
        }
        return await self._async_services_done(data)

    async def _async_services_done(self, data: dict[str, Any]) -> Any:
        """Finish with the services and what they need."""
        self._credentials = data
        return await self._async_finish_exchange()

    async def _async_finish_exchange(self) -> Any:
        """Go on with the services chosen; the handler has the step."""
        raise NotImplementedError

    async def _async_step_service(
        self, service: type[ElectricityPricesExchangeService], user_input: dict[str, Any] | None = None
    ) -> Any:
        """Ask for the token of a service or the confirmation it wants."""
        step_id = f"{self._reason}_{service.key}"
        confirm = service.requires_confirmation
        # A token that is there may stay
        kept = bool(service.credentials) and all(self._credentials.get(field.key) for field in service.credentials)
        error = None
        outcome = None
        if self._check is not None:
            outcome = self._check_token(step_id, service)
        elif user_input is not None:
            entered = {field.key: value for field in service.credentials if (value := user_input.get(field.key))}
            if confirm and not user_input.get(CONF_CONFIRM):
                error = "not_confirmed"
            elif not kept and len(entered) < len(service.credentials):
                # An empty field is no token
                error = "auth"
            else:
                outcome = self._check_token(step_id, service, entered) if entered else (None, entered)
        if isinstance(outcome, dict):
            return outcome
        if outcome is not None:
            error, entered = outcome
            if error is None:
                self._credentials |= entered
                self._pending.remove(service.key)
                return await self._async_next_service_step()

        return self.async_show_form(
            step_id=step_id,
            data_schema=get_credentials_schema(service, confirm=confirm, optional=kept),
            errors={"base": error} if error else None,
            description_placeholders=_placeholders(service),
        )

    def _check_token(
        self, step_id: str, service: type[ElectricityPricesExchangeService], entered: dict[str, Any] | None = None
    ) -> Any | tuple[str | None, dict[str, Any]]:
        """
        Start or follow the check of a token, which can take up to a minute.

        Args:
            step_id: The step that asks, which Home Assistant calls again when the check ends.
            service: The service the token is for.
            entered: What to check, or None to follow the check that runs.

        Returns:
            What the dialog shows meanwhile, or the key of the error (None for none) with what was entered.

        """
        if entered is not None:
            self._check = (self.hass.async_create_task(async_check_service(self.hass, service, entered)), entered)
            self._check_shown = False
        assert self._check is not None
        task, entered = self._check
        if not task.done():
            self._check_shown = True
            # Under another name than the form: Home Assistant tells the dialog that a progress step has ended only if
            # the next one is called differently, and it would wait forever
            return self.async_show_progress(
                step_id=f"{CHECK_STEP}{step_id}",
                progress_action="check_token",
                progress_task=task,
                description_placeholders=_placeholders(service),
            )
        if self._check_shown:
            # A progress step has to be closed before anything else can follow it
            self._check_shown = False
            return self.async_show_progress_done(next_step_id=step_id)
        self._check = None
        return task.result(), entered


class ElectricityPricesExchangeEntrySteps(ElectricityPricesExchangeSteps, ConfigFlow):
    """The steps only the config flow has: starting a setup, and changing or renewing what an entry has."""

    def exchange_service_step(self, step: str) -> Callable[..., Any] | None:
        """Return the step of a service, which Home Assistant looks up by name."""
        reason, _, key = step.removeprefix(CHECK_STEP).partition("_")
        if reason == "reauth" and (service := EXCHANGE_SERVICES.get(key)) is not None:
            return partial(self._async_step_reauth_service, service)
        return super().exchange_service_step(step)

    async def _async_start_exchange(self) -> ConfigFlowResult:
        """Start a new setup with the zones, then choose the services that have them."""
        await self.async_set_unique_id(f"{ElectricityPricesExchangeProvider.key}_public")
        await async_load_translations(self.hass, self._language)
        self._abort_if_unique_id_configured(
            error="source_already_configured",
            description_placeholders={"provider": source_name(ElectricityPricesExchangeProvider, self._language)},
        )
        self._reason = "service"
        self._credentials = {}
        return await self.async_step_zones()

    async def async_step_zones(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the zones; the handler has the step."""
        raise NotImplementedError

    async def async_step_reconfigure_exchange(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the services of the entry, their order and what they need."""
        entry = self._get_reconfigure_entry()
        self._reason = "reconfigure"
        self._credentials = ElectricityPricesExchangeProvider.config_from(entry.data)
        return await self._async_step_services(
            "reconfigure_exchange",
            list(EXCHANGE_SERVICES),
            ElectricityPricesExchangeProvider.chosen(entry.data),
            user_input,
        )

    def _uncovered(self, services: list[str]) -> list[str]:
        """Return the homes, or in the setup the chosen zones, whose price zone none of the services has."""
        if self._reason != "reconfigure":
            return super()._uncovered(services)
        zones = ElectricityPricesExchangeProvider.zones_of(services)
        entry = self._get_reconfigure_entry()
        return [home.title for home in iter_home_configs(entry) if home.home_id not in zones]

    async def _async_services_done(self, data: dict[str, Any]) -> ConfigFlowResult:
        """Change the entry that exists, or go on with the setup."""
        if self._reason == "reconfigure":
            return self._update_exchange_entry(self._get_reconfigure_entry(), data, "reconfigure")
        return await super()._async_services_done(data)

    async def async_step_reauth_exchange(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Ask for a new token of the service that rejected its own."""
        service = next(
            EXCHANGE_SERVICES[key]
            for key in ElectricityPricesExchangeProvider.chosen(entry_data)
            if EXCHANGE_SERVICES[key].credentials
        )
        return await self._async_step_reauth_service(service)

    async def _async_step_reauth_service(
        self, service: type[ElectricityPricesExchangeService], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the token of a service that rejected it."""
        step_id = f"reauth_{service.key}"
        error = None
        outcome = None
        if self._check is not None:
            outcome = self._check_token(step_id, service)
        elif user_input is not None:
            if all(user_input.get(field.key) for field in service.credentials):
                outcome = self._check_token(step_id, service, user_input)
            else:
                error = "auth"
        if isinstance(outcome, dict):
            return cast("ConfigFlowResult", outcome)
        if outcome is not None:
            error, entered = outcome
            if error is None:
                entry = self._get_reauth_entry()
                data = ElectricityPricesExchangeProvider.config_from(entry.data) | entered
                return self._update_exchange_entry(entry, data, "reauth")

        return self.async_show_form(
            step_id=step_id,
            data_schema=get_credentials_schema(service),
            errors={"base": error} if error else None,
            description_placeholders=_placeholders(service),
        )

    def _update_exchange_entry(self, entry: ConfigEntry, data: dict[str, Any], reason: str) -> ConfigFlowResult:
        """Put the services and what they need into the entry, and reload it."""
        kept = (CONF_PROVIDER, CONF_ACCOUNT_ID, CONF_ACCOUNT_NAME)
        # async_update_reload_and_abort reports entries with an update listener, which this one has.
        self.hass.config_entries.async_update_entry(entry, data={key: entry.data[key] for key in kept} | data)
        ir.async_delete_issue(self.hass, DOMAIN, rejected_issue_id(entry.entry_id))
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=f"{reason}_successful")


def _placeholders(service: type[ElectricityPricesExchangeService]) -> dict[str, str]:
    """Return what the texts of a service's step and its errors refer to."""
    return {"provider": service.name, **service.setup_placeholders}
