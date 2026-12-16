"""Config flow for electricity_prices: connect a price source, reconfigure and reauth."""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.const import CONF_PROVIDER, DOMAIN, SUBENTRY_TYPE_HOME
from custom_components.electricity_prices.utils.providers import create_provider
from homeassistant import config_entries
from homeassistant.const import CONF_ACCESS_TOKEN
from homeassistant.core import callback

from .schemas import get_access_token_schema, get_homes_schema
from .schemas.config import CONF_HOMES
from .subentry_flow import ElectricityPricesHomeSubentryFlowHandler, home_subentry_data
from .validators import async_read_account

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesAccount

TIBBER_TOKEN_URL = "https://developer.tibber.com/settings/access-token"


class ElectricityPricesConfigFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):
    """Connect a price source; each home it has prices for becomes a subentry."""

    VERSION = 1

    def __init__(self) -> None:
        """Start without a connection."""
        self._data: dict[str, Any] = {}
        self._account: ElectricityPricesAccount | None = None

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls,
        config_entry: config_entries.ConfigEntry,
    ) -> dict[str, type[config_entries.ConfigSubentryFlow]]:
        """Return what can be added to a connected price source."""
        return {SUBENTRY_TYPE_HOME: ElectricityPricesHomeSubentryFlowHandler}

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Start with the only price source there is so far."""
        return await self.async_step_tibber()

    async def async_step_tibber(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Ask for the Tibber access token."""
        errors: dict[str, str] = {}

        if user_input is not None:
            account, errors = await self._async_connect_tibber(user_input)
            if account is not None:
                await self.async_set_unique_id(f"{ElectricityPricesTibberProvider.key}_{account.id}")
                self._abort_if_unique_id_configured()
                self._account = account
                if any(channel.has_prices for channel in account.channels):
                    return await self.async_step_homes()
                errors = {"base": "no_homes"}

        return self._show_token_form("tibber", errors)

    async def async_step_homes(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Let the user pick the homes to set up."""
        channels = [channel for channel in self._account.channels if channel.has_prices] if self._account else []
        errors: dict[str, str] = {}

        if user_input is not None:
            if selected := [channel for channel in channels if channel.id in user_input[CONF_HOMES]]:
                return self.async_create_entry(
                    title=ElectricityPricesTibberProvider.name,
                    data=self._data,
                    subentries=[home_subentry_data(channel) for channel in selected],
                )
            errors = {CONF_HOMES: "no_home_selected"}

        return self.async_show_form(step_id="homes", data_schema=get_homes_schema(channels), errors=errors)

    async def async_step_reconfigure(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Replace the access token of a connection."""
        return await self._async_step_replace_token("reconfigure", self._get_reconfigure_entry(), user_input)

    async def async_step_reauth(
        self,
        entry_data: dict[str, Any],
    ) -> config_entries.ConfigFlowResult:
        """Start over with the token after the price source rejected it."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> config_entries.ConfigFlowResult:
        """Ask for a token that works."""
        return await self._async_step_replace_token("reauth_confirm", self._get_reauth_entry(), user_input)

    async def _async_step_replace_token(
        self,
        step_id: str,
        entry: config_entries.ConfigEntry,
        user_input: dict[str, Any] | None,
    ) -> config_entries.ConfigFlowResult:
        """Take a new token for the same account; one of another account would orphan the homes."""
        errors: dict[str, str] = {}

        if user_input is not None:
            account, errors = await self._async_connect_tibber(user_input)
            if account is not None:
                await self.async_set_unique_id(f"{ElectricityPricesTibberProvider.key}_{account.id}")
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                # A loaded entry reloads through its update listener, one that failed to set up has none.
                if entry.update_listeners:
                    return self.async_update_and_abort(entry, data_updates=self._data)
                return self.async_update_reload_and_abort(entry, data_updates=self._data)

        return self._show_token_form(step_id, errors)

    async def _async_connect_tibber(
        self, user_input: dict[str, Any]
    ) -> tuple[ElectricityPricesAccount | None, dict[str, str]]:
        """Try the submitted token and keep it as the entry's data."""
        self._data = {
            CONF_PROVIDER: ElectricityPricesTibberProvider.key,
            CONF_ACCESS_TOKEN: user_input[CONF_ACCESS_TOKEN].strip(),
        }
        account, error = await async_read_account(create_provider(self.hass, self._data))
        return account, {"base": error} if error else {}

    def _show_token_form(self, step_id: str, errors: dict[str, str]) -> config_entries.ConfigFlowResult:
        return self.async_show_form(
            step_id=step_id,
            data_schema=get_access_token_schema(),
            errors=errors,
            description_placeholders={"token_url": TIBBER_TOKEN_URL},
        )


__all__ = ["ElectricityPricesConfigFlowHandler"]
