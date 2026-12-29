"""Main config flow for electricity_prices integration."""

from functools import partial
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import PROVIDERS, ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES, zones_in
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_PROVIDER,
    DOMAIN,
    LOGGER,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from custom_components.electricity_prices.utils.providers import find_provider, source_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.translation import async_get_translations

from .exchange_flow import ElectricityPricesExchangeSteps
from .fees import ElectricityPricesFeesSteps
from .home_flow import ElectricityPricesHomeFlowHandler
from .homes import async_home_options, get_home_error, home_option, home_subentry_data
from .options_flow import ElectricityPricesOptionsFlowHandler
from .schemas import CONF_HOMES, get_credentials_schema, get_homes_schema
from .takeover_flow import ElectricityPricesTakeoverSteps
from .validators import async_check_credentials
from .view_flow import ElectricityPricesViewFlowHandler

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesHome,
        ElectricityPricesProvider,
    )
    from homeassistant.config_entries import ConfigSubentryData, ConfigSubentryFlow


class ElectricityPricesConfigFlowHandler(
    ElectricityPricesExchangeSteps,
    ElectricityPricesFeesSteps,
    ElectricityPricesTakeoverSteps,
    ConfigFlow,
    domain=DOMAIN,
):
    """
    Config flow for electricity_prices.

    Every price source has steps of its own for setup, reauth and reconfigure (`<key>`, `reauth_<key>` and
    `reconfigure_<key>`), so that each has its own texts. Their forms are built from the credentials the source
    declares (see __getattr__).
    """

    VERSION = 1

    _provider: type[ElectricityPricesProvider]
    _credentials: dict[str, Any]
    _account: ElectricityPricesAccount

    def __getattr__(self, name: str) -> Callable[..., Any]:
        """Offer the steps of every registered price source, which Home Assistant looks up by name."""
        step = name.removeprefix("async_step_")
        if step != name:
            if provider := PROVIDERS.get(step):
                return partial(self._async_step_credentials, provider)
            reason, _, key = step.partition("_")
            if reason in ("reauth", "reconfigure") and (provider := PROVIDERS.get(key)):
                return partial(self._async_step_replace_credentials, reason, provider)
            if service_step := self.exchange_service_step(step):
                return service_step
        msg = f"{type(self).__name__!r} object has no attribute {name!r}"
        raise AttributeError(msg)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls,
        config_entry: ConfigEntry,
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return subentries supported by this integration."""
        return {
            SUBENTRY_TYPE_HOME: ElectricityPricesHomeFlowHandler,
            SUBENTRY_TYPE_TIME_TRAVEL: ElectricityPricesViewFlowHandler,
        }

    @staticmethod
    @callback
    def async_get_options_flow(_config_entry: ConfigEntry) -> OptionsFlow:
        """Create an options flow for this configentry."""
        return ElectricityPricesOptionsFlowHandler()

    def is_matching(self, other_flow: dict) -> bool:
        """Return True if match_dict matches this flow."""
        return bool(other_flow.get("domain") == DOMAIN)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Handle reauth flow when the price source no longer accepts the credentials."""
        provider = PROVIDERS[entry_data[CONF_PROVIDER]]
        if provider is ElectricityPricesExchangeProvider:
            return await self.async_step_reauth_exchange(dict(entry_data))
        return await self._async_step_replace_credentials("reauth", provider)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user replace the credentials, or change the services of exchange prices."""
        if (provider := find_provider(self._get_reconfigure_entry())) is None:
            return self.async_abort(reason="source_gone")
        if provider is ElectricityPricesExchangeProvider:
            return await self.async_step_reconfigure_exchange()
        return await self._async_step_replace_credentials("reconfigure", provider)

    async def _async_step_replace_credentials(
        self, reason: str, provider: type[ElectricityPricesProvider], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials of the account the entry is connected to."""
        if not provider.credentials:
            return self.async_abort(reason="no_credentials", description_placeholders={"provider": provider.name})

        error = None
        if user_input is not None:
            entry = self._get_reauth_entry() if reason == "reauth" else self._get_reconfigure_entry()
            account, error = await async_check_credentials(self.hass, provider, user_input)
            if account is not None and account.id != entry.data[CONF_ACCOUNT_ID]:
                error = "wrong_account"
            if error is None:
                # async_update_reload_and_abort reports entries with an update listener, which this one has.
                self.hass.config_entries.async_update_entry(entry, data={**entry.data, **user_input})
                self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason=f"{reason}_successful")

        return self._show_credentials_form(f"{reason}_{provider.key}", provider, error)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user choose the price source, or take over what the old integration has."""
        takeover = ["takeover"] if self.offers_takeover() else []
        return self.async_show_menu(step_id="user", menu_options=[*takeover, *PROVIDERS])

    async def _async_step_credentials(
        self, provider: type[ElectricityPricesProvider], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Take the credentials for a price source and look up the account they belong to."""
        error = None
        if user_input is not None:
            credentials = dict(user_input)
            account, error = await async_check_credentials(self.hass, provider, credentials)
            if account is not None:
                await self.async_set_unique_id(f"{provider.key}_{account.id}")
                self._abort_if_unique_id_configured(description_placeholders={"provider": provider.name})
                if not account.homes:
                    LOGGER.error("The %s account has no homes", provider.name)
                    return self.async_abort(reason="no_homes", description_placeholders={"provider": provider.name})
                LOGGER.debug("%s account received with %d home(s)", provider.name, len(account.homes))
                self._provider = provider
                self._credentials = credentials
                self._account = account
                return await self.async_step_homes()

        return self._show_credentials_form(provider.key, provider, error, user_input)

    def _show_credentials_form(
        self,
        step_id: str,
        provider: type[ElectricityPricesProvider],
        error: str | None,
        suggested: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Show the form with the credentials of a price source."""
        schema = get_credentials_schema(provider)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors={"base": error} if error else None,
            description_placeholders={"provider": provider.name, **provider.setup_placeholders},
        )

    async def async_step_zones(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """
        Let the user choose the price zones.

        Exchange prices ask for them before the services, which depend on them; another source with zones has them as
        the homes of its account.
        """
        if self._reason != "service" or self._zones is not None or hasattr(self, "_provider"):
            return await self.async_step_homes(user_input)

        may_be_empty = self._has_homes()
        error = None
        if user_input is not None:
            if user_input[CONF_HOMES] or may_be_empty:
                self._zones = list(user_input[CONF_HOMES])
                return await self.async_step_exchange()
            error = "no_zone_selected"

        country = self.hass.config.country or ""
        nearby = zones_in(country, frozenset(ZONES))
        return self.async_show_form(
            step_id="zones",
            data_schema=self.add_suggested_values_to_schema(
                get_homes_schema([home_option(zone.as_home()) for zone in ZONES.values()]),
                {CONF_HOMES: list(nearby) if len(nearby) == 1 and not may_be_empty else []},
            ),
            errors={CONF_HOMES: error} if error else None,
            description_placeholders={"move_hint": await self._async_move_hint(may_be_empty)},
        )

    async def _async_finish_exchange(self) -> ConfigFlowResult:
        """Create the entry with the chosen zones, which are known without asking anybody."""
        provider = ElectricityPricesExchangeProvider
        account, error = await async_check_credentials(self.hass, provider, self._credentials)
        if account is None:
            return self.async_abort(reason=error or "unknown", description_placeholders={"provider": provider.name})
        self._provider = provider
        self._account = account
        return await self._async_create_source_entry([home for home in account.homes if home.id in (self._zones or ())])

    async def async_step_homes(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user select the homes to set up, and create the entry with a subentry for each."""
        homes = self._account.homes
        # With a home set up already, the source may be added only to move that home to it (see source_change.py)
        may_be_empty = self._has_homes()
        error = None
        rejected: list[ElectricityPricesHome] = []

        if user_input is not None:
            selected = [home for home in homes if home.id in user_input[CONF_HOMES]]
            error = next(filter(None, map(get_home_error, selected)), None)
            if not selected and not may_be_empty:
                error = "no_home_selected"
            rejected = [home for home in selected if get_home_error(home) == error]
            if error is None:
                return await self._async_create_source_entry(selected)

        options = await async_home_options(self.hass, self._provider, self._credentials, homes)
        return self.async_show_form(
            step_id="zones" if self._provider.offers_zones else "homes",
            data_schema=self.add_suggested_values_to_schema(
                get_homes_schema(options),
                user_input or {CONF_HOMES: self._suggested_homes()},
            ),
            errors={CONF_HOMES: error} if error else None,
            description_placeholders={
                "provider": await self._async_source_name(),
                "homes": ", ".join(home.name or home.id for home in rejected),
                "move_hint": await self._async_move_hint(may_be_empty),
            },
        )

    async def _async_create_source_entry(self, homes: list[ElectricityPricesHome]) -> ConfigFlowResult:
        """Ask for what the source leaves out, then create the entry with a subentry for each home."""
        return await self._async_ask_fees(self._provider, [home_subentry_data(home) for home in homes])

    async def _async_fees_done(self, homes: list[ConfigSubentryData]) -> ConfigFlowResult:
        """Create the entry of the price source."""
        name = await self._async_source_name()
        return self.async_create_entry(
            title=f"{name} ({self._account.name})" if self._account.name else name,
            data={
                CONF_PROVIDER: self._provider.key,
                **self._credentials,
                CONF_ACCOUNT_ID: self._account.id,
                CONF_ACCOUNT_NAME: self._account.name,
            },
            subentries=homes,
        )

    async def _async_move_hint(self, may_be_empty: bool) -> str:
        """Return the note on moving a home, where nothing needs to be selected."""
        if not may_be_empty:
            return ""
        texts = await async_get_translations(self.hass, self.hass.config.language, "selector", {DOMAIN})
        return f"\n\n{texts[f'component.{DOMAIN}.selector.source_change.options.move_hint']}"

    async def _async_source_name(self) -> str:
        """Return what users call the price source that is being set up."""
        await async_load_translations(self.hass, self.hass.config.language)
        return source_name(self._provider, self.hass.config.language)

    def _has_homes(self) -> bool:
        """Return whether any price source has a home set up."""
        return any(
            subentry.subentry_type == SUBENTRY_TYPE_HOME
            for entry in self._async_current_entries()
            for subentry in entry.subentries.values()
        )

    def _suggested_homes(self) -> list[str]:
        """Return every home of an account that has a contract."""
        # Nothing is suggested to who may be about to move a home: a second one of the same place is easy to add
        if self._has_homes() or self._provider.offers_zones:
            return []
        return [home.id for home in self._account.homes if get_home_error(home) is None]
