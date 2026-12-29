"""
The steps of the price source "Exchange prices": which services, in which order, and what each of them needs.

The same steps set the source up and change it later. A service that needs something has a step of its own, with its
own texts: `service_<key>` in the setup, `reconfigure_<key>` later and `reauth_<key>` for a rejected token.
"""

from functools import partial
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import CONF_SERVICES, EXCHANGE_SERVICES, ElectricityPricesExchangeProvider
from custom_components.electricity_prices.const import CONF_ACCOUNT_ID, CONF_ACCOUNT_NAME, CONF_PROVIDER, DOMAIN
from custom_components.electricity_prices.coordinator.repairs import rejected_issue_id
from custom_components.electricity_prices.utils.home_config import iter_home_configs
from custom_components.electricity_prices.utils.providers import source_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import issue_registry as ir

from .schemas import CONF_CONFIRM, CONF_SERVICE_SLOT, get_credentials_schema, get_services_schema
from .validators import async_check_service

if TYPE_CHECKING:
    from collections.abc import Callable

    from custom_components.electricity_prices.api import ElectricityPricesExchangeService
    from homeassistant.config_entries import ConfigEntry

# What a new setup starts with: no account, permitted, and the widest use of those
DEFAULT_SERVICES = ("energy_charts",)

SERVICE_STEPS = ("service", "reconfigure", "reauth")
"""What the step of a service is called: the reason, then its key."""


class ElectricityPricesExchangeSteps(ConfigFlow):
    """Steps of the config flow for exchange prices. Mixed into the handler, which sets `_advised_services`."""

    _advised_services: tuple[str, ...] = ()
    _services: list[str]
    _credentials: dict[str, Any]
    _pending: list[str]
    # "service" in the setup, "reconfigure" for an entry that exists
    _reason = "service"

    def exchange_service_step(self, step: str) -> Callable[..., Any] | None:
        """Return the step of a service, which Home Assistant looks up by name."""
        reason, _, key = step.partition("_")
        if reason not in SERVICE_STEPS or (service := EXCHANGE_SERVICES.get(key)) is None:
            return None
        if reason == "reauth":
            return partial(self._async_step_reauth_service, service)
        return partial(self._async_step_service, service)

    async def async_step_exchange(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the services of a new setup."""
        await self.async_set_unique_id(f"{ElectricityPricesExchangeProvider.key}_public")
        await async_load_translations(self.hass, self.hass.config.language)
        self._abort_if_unique_id_configured(
            error="source_already_configured",
            description_placeholders={
                "provider": source_name(ElectricityPricesExchangeProvider, self.hass.config.language)
            },
        )
        self._reason = "service"
        self._credentials = {}
        return await self._async_step_services("exchange", list(self._advised_services or DEFAULT_SERVICES), user_input)

    async def async_step_reconfigure_exchange(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change the services of the entry, their order and what they need."""
        entry = self._get_reconfigure_entry()
        self._reason = "reconfigure"
        self._credentials = ElectricityPricesExchangeProvider.config_from(entry.data)
        return await self._async_step_services(
            "reconfigure_exchange", ElectricityPricesExchangeProvider.chosen(entry.data), user_input
        )

    async def _async_step_services(
        self, step_id: str, current: list[str], user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Show the services and their order, and go on to what the chosen ones need."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        slots = [CONF_SERVICE_SLOT.format(slot) for slot in range(1, len(EXCHANGE_SERVICES) + 1)]
        if user_input is not None:
            services = [user_input[slot] for slot in slots if user_input.get(slot)]
            current = services
            if len(set(services)) != len(services):
                errors = {"base": "duplicate_service"}
            elif self._reason == "reconfigure" and (homes := self._uncovered_homes(services)):
                errors = {"base": "zone_not_covered"}
                placeholders["homes"] = ", ".join(homes)
            else:
                self._services = services
                self._pending = [key for key in services if self._needs_step(key)]
                return await self._async_next_service_step()

        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                get_services_schema(list(EXCHANGE_SERVICES)), dict(zip(slots, current, strict=False))
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _uncovered_homes(self, services: list[str]) -> list[str]:
        """Return the homes whose price zone none of the services has."""
        zones = ElectricityPricesExchangeProvider.zones_of(services)
        return [home.title for home in iter_home_configs(self._get_reconfigure_entry()) if home.home_id not in zones]

    def _needs_step(self, key: str) -> bool:
        """Return whether a chosen service asks for something: a token, or a tick if it is new to the entry."""
        service = EXCHANGE_SERVICES[key]
        if service.credentials:
            return True
        return service.requires_confirmation and not (
            self._reason == "reconfigure" and key in self._credentials.get(CONF_SERVICES, ())
        )

    async def _async_next_service_step(self) -> ConfigFlowResult:
        """Go to the next service that asks for something, or finish."""
        if self._pending:
            return await self._async_step_service(EXCHANGE_SERVICES[self._pending[0]])
        data = {CONF_SERVICES: self._services} | {
            field.key: self._credentials[field.key]
            for key in self._services
            for field in EXCHANGE_SERVICES[key].credentials
        }
        if self._reason == "reconfigure":
            return self._update_exchange_entry(self._get_reconfigure_entry(), data, "reconfigure")
        self._credentials = data
        return await self._async_finish_exchange()

    async def _async_finish_exchange(self) -> ConfigFlowResult:
        """Go on with the zones; the handler creates the entry."""
        raise NotImplementedError

    async def _async_step_service(
        self, service: type[ElectricityPricesExchangeService], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the token of a service or the confirmation it wants."""
        step_id = f"{self._reason}_{service.key}"
        confirm = service.requires_confirmation
        # A token that is there may stay
        kept = bool(service.credentials) and all(self._credentials.get(field.key) for field in service.credentials)
        error = None
        if user_input is not None:
            entered = {field.key: value for field in service.credentials if (value := user_input.get(field.key))}
            if confirm and not user_input.get(CONF_CONFIRM):
                error = "not_confirmed"
            elif entered:
                error = await async_check_service(self.hass, service, entered)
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
        error = None
        if user_input is not None:
            error = await async_check_service(self.hass, service, user_input)
            if error is None:
                entry = self._get_reauth_entry()
                data = ElectricityPricesExchangeProvider.config_from(entry.data) | user_input
                return self._update_exchange_entry(entry, data, "reauth")

        return self.async_show_form(
            step_id=f"reauth_{service.key}",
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
