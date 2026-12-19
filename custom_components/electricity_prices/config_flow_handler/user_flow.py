"""Main config flow for electricity_prices integration."""

from functools import partial
from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import PROVIDERS
from custom_components.electricity_prices.config_flow_handler.options_flow import ElectricityPricesOptionsFlowHandler
from custom_components.electricity_prices.config_flow_handler.schemas import (
    get_account_choice_schema,
    get_credentials_schema,
    get_select_home_schema,
)
from custom_components.electricity_prices.config_flow_handler.subentry_flow import ElectricityPricesSubentryFlowHandler
from custom_components.electricity_prices.config_flow_handler.validators import async_check_credentials
from custom_components.electricity_prices.const import (
    CONF_ACCOUNT_ID,
    CONF_ACCOUNT_NAME,
    CONF_HOME,
    CONF_HOME_ID,
    CONF_PROVIDER,
    DOMAIN,
    LOGGER,
    get_default_currency_for_country,
    get_default_options,
)
from custom_components.electricity_prices.logic.subscription import PHASE_ENDED, PHASE_PENDING, get_subscription_phase
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from custom_components.electricity_prices.utils.providers import get_provider
from custom_components.electricity_prices.utils.translations import get_translation
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import SelectOptionDict
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesHome,
        ElectricityPricesProvider,
    )
    from homeassistant.config_entries import ConfigSubentryFlow

NEW_ACCOUNT = "new_account"


class ElectricityPricesConfigFlowHandler(ConfigFlow, domain=DOMAIN):
    """
    Config flow for electricity_prices.

    Every price source has a setup and a reauth step of its own, `<key>` and `reauth_<key>`, so that each has its own
    texts. Their forms are built from the credentials the source declares (see __getattr__).
    """

    VERSION = 1
    # 1.1: the day's price range of a period (day_price_*) is in the display unit, no longer
    # always in ct/øre; 1.2: period flex is a share of the gap between the daily min/max and
    # the mean; 1.3: attribute keys ending in _% now end in _percent (see
    # migrations.async_migrate_entry_version)
    MINOR_VERSION = 3

    _provider: type[ElectricityPricesProvider]
    _credentials: dict[str, Any]
    _account: ElectricityPricesAccount

    def __getattr__(self, name: str) -> Callable[..., Any]:
        """Offer the steps of every registered price source, which Home Assistant looks up by name."""
        step = name.removeprefix("async_step_")
        if step != name:
            if provider := PROVIDERS.get(step):
                return partial(self._async_step_credentials, provider)
            if provider := PROVIDERS.get(step.removeprefix("reauth_")):
                return partial(self._async_step_reauth_credentials, provider)
        msg = f"{type(self).__name__!r} object has no attribute {name!r}"
        raise AttributeError(msg)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls,
        config_entry: ConfigEntry,
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return subentries supported by this integration."""
        # A time-travel view needs a home to travel through - entries without a
        # home_id (should not exist, but setup guards against it too) get none.
        if not config_entry.data.get(CONF_HOME_ID):
            return {}
        return {SUBENTRY_TYPE_TIME_TRAVEL: ElectricityPricesSubentryFlowHandler}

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
        return await self._async_step_reauth_credentials(PROVIDERS[entry_data[CONF_PROVIDER]])

    async def _async_step_reauth_credentials(
        self, provider: type[ElectricityPricesProvider], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials that still reach the home of the entry being reauthenticated."""
        error = None
        if user_input is not None:
            reauth_entry = self._get_reauth_entry()
            account, error = await async_check_credentials(self.hass, provider, user_input)
            if account is not None and account.home(reauth_entry.data[CONF_HOME_ID]) is None:
                error = "missing_homes"
            if error is None:
                # async_update_reload_and_abort reports entries with an update listener, which this one has.
                self.hass.config_entries.async_update_entry(reauth_entry, data={**reauth_entry.data, **user_input})
                self.hass.config_entries.async_schedule_reload(reauth_entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self._show_credentials_form(f"reauth_{provider.key}", provider, error)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Offer the accounts already set up, or go on to a new one."""
        if self.hass.config_entries.async_entries(DOMAIN):
            return await self.async_step_account_choice()
        return await self.async_step_provider()

    async def async_step_account_choice(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let user choose between an existing account and a new one."""
        if user_input is not None:
            choice = user_input["account_choice"]
            if choice == NEW_ACCOUNT:
                return await self.async_step_provider()

            entry = self.hass.config_entries.async_get_entry(choice)
            if entry is None or entry.domain != DOMAIN:
                return self.async_abort(reason="unknown")
            provider = get_provider(entry)
            return await self._async_step_credentials(
                provider, {field.key: entry.data[field.key] for field in provider.credentials}
            )

        one_entry_per_account: dict[tuple[str, str], ConfigEntry] = {}
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            one_entry_per_account.setdefault((entry.data[CONF_PROVIDER], entry.data[CONF_ACCOUNT_ID]), entry)

        options = [
            SelectOptionDict(
                value=entry.entry_id,
                label=f"{get_provider(entry).name}: {entry.title} ({entry.data[CONF_ACCOUNT_NAME]})",
            )
            for entry in one_entry_per_account.values()
        ]
        new_account = get_translation(["selector", "account_choice", "options", NEW_ACCOUNT], self.hass.config.language)
        options.append(SelectOptionDict(value=NEW_ACCOUNT, label=new_account or "Add another account"))
        return self.async_show_form(step_id="account_choice", data_schema=get_account_choice_schema(options))

    async def async_step_provider(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user choose the price source, as soon as there is more than one."""
        if len(PROVIDERS) > 1:
            return self.async_show_menu(step_id="provider", menu_options=list(PROVIDERS))
        return await self._async_step_credentials(next(iter(PROVIDERS.values())))

    async def _async_step_credentials(
        self, provider: type[ElectricityPricesProvider], user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Take the credentials for a price source, typed in or copied from an existing account."""
        if user_input is None and not provider.credentials:
            user_input = {}

        error = None
        if user_input is not None:
            account, error = await async_check_credentials(self.hass, provider, user_input)
            if account is not None:
                if not account.homes:
                    LOGGER.error("The %s account has no homes", provider.name)
                    return self.async_abort(reason="unknown")
                LOGGER.debug("%s account received with %d home(s)", provider.name, len(account.homes))
                self._provider = provider
                self._credentials = user_input
                self._account = account
                return await self.async_step_select_home()

        return self._show_credentials_form(provider.key, provider, error, user_input)

    def _show_credentials_form(
        self,
        step_id: str,
        provider: type[ElectricityPricesProvider],
        error: str | None,
        suggested: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Show the form with the credentials of a price source."""
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(get_credentials_schema(provider), suggested),
            errors={"base": error} if error else None,
            description_placeholders={"provider": provider.name, **provider.setup_placeholders},
        )

    async def async_step_select_home(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle home selection during initial setup."""
        configured_home_ids = {
            entry.data.get(CONF_HOME_ID)
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_PROVIDER) == self._provider.key
        }
        available_homes = [home for home in self._account.homes if home.id not in configured_home_ids]
        if not available_homes:
            return self.async_abort(
                reason="already_configured", description_placeholders={"provider": self._provider.name}
            )

        error = None
        if user_input is not None:
            home = next((home for home in available_homes if home.id == user_input[CONF_HOME_ID]), None)
            if home is None:
                return self.async_abort(reason="unknown")

            error = {"none": "no_active_subscription", "expired": "subscription_expired"}.get(
                self._get_subscription_status(home)
            )
            if error is None:
                return await self._async_create_home_entry(home)

        return self.async_show_form(
            step_id="select_home",
            data_schema=get_select_home_schema(
                [
                    SelectOptionDict(value=home.id, label=self._get_home_title_with_status(home))
                    for home in available_homes
                ]
            ),
            errors={CONF_HOME_ID: error} if error else None,
            description_placeholders={"provider": self._provider.name},
        )

    async def _async_create_home_entry(self, home: ElectricityPricesHome) -> ConfigFlowResult:
        """Create the entry of the selected home."""
        await self.async_set_unique_id(f"{self._provider.key}_{self._account.id}_{home.id}")
        self._abort_if_unique_id_configured(description_placeholders={"provider": self._provider.name})

        return self.async_create_entry(
            title=home.address or home.name or home.id,
            data={
                CONF_PROVIDER: self._provider.key,
                **self._credentials,
                CONF_ACCOUNT_ID: self._account.id,
                CONF_ACCOUNT_NAME: self._account.name,
                CONF_HOME_ID: home.id,
                CONF_HOME: home.as_dict(include_raw=False),
            },
            description=self._account.name,
            options=get_default_options(home.currency or get_default_currency_for_country(home.country)),
        )

    @staticmethod
    def _get_subscription_status(home: ElectricityPricesHome) -> str:
        """
        Check subscription status of home.

        Returns:
            - "active": There are prices for the home, with a running contract or from a source without contracts
            - "future": The contract starts in the future and has no prices yet (pending)
            - "expired": The contract has ended
            - "none": Neither a contract nor prices exist

        """
        if home.contract is None:
            return "active" if home.currency else "none"
        phase = get_subscription_phase(home.contract, dt_util.now())
        return {PHASE_ENDED: "expired", PHASE_PENDING: "future"}.get(phase, "active")

    def _get_home_title_with_status(self, home: ElectricityPricesHome) -> str:
        """Generate a user-friendly title for a home with subscription status."""
        notes = {
            "none": " ⚠️ (No active contract)",
            "expired": " ⚠️ (Contract expired)",
            "future": " ⚠️ (Contract starts soon)",
        }
        return f"{home.name or home.id}{notes.get(self._get_subscription_status(home), '')}"
