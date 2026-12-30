"""
Signing in at a price source, for the setup and for moving a home to an account that is not set up yet.

Each source with a login has a step of its own, named by its key, so that each has its own texts.
"""

from typing import TYPE_CHECKING, Any

from custom_components.electricity_prices.const import CONF_ACCOUNT_ID, CONF_ACCOUNT_NAME, CONF_PROVIDER
from custom_components.electricity_prices.utils.providers import source_name

from .schemas import get_credentials_schema
from .validators import async_check_credentials

if TYPE_CHECKING:
    from collections.abc import Mapping

    from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesProvider
    from homeassistant.data_entry_flow import FlowHandler

    _Base = FlowHandler[Any, Any, Any]
else:
    _Base = object


def new_entry(
    provider: type[ElectricityPricesProvider],
    account: ElectricityPricesAccount,
    credentials: Mapping[str, Any],
    language: str,
) -> tuple[str, str, dict[str, Any]]:
    """Return title, unique ID and data of the entry of an account. Load the translations of the language first."""
    name = source_name(provider, language)
    return (
        f"{name} ({account.name})" if account.name else name,
        f"{provider.key}_{account.id}",
        {
            CONF_PROVIDER: provider.key,
            **credentials,
            CONF_ACCOUNT_ID: account.id,
            CONF_ACCOUNT_NAME: account.name,
        },
    )


class ElectricityPricesCredentialSteps(_Base):
    """Ask for the credentials of a price source. Each handler says in `_async_account_checked()` what comes after."""

    async def _async_account_checked(
        self, provider: type[ElectricityPricesProvider], credentials: dict[str, Any], account: ElectricityPricesAccount
    ) -> Any:
        """Go on with the account of the credentials, or return the key of the form error that keeps the form open."""
        raise NotImplementedError

    async def _async_step_credentials(
        self, provider: type[ElectricityPricesProvider], user_input: dict[str, Any] | None = None
    ) -> Any:
        """Take the credentials for a price source and look up the account they belong to."""
        error = None
        if user_input is not None:
            credentials = dict(user_input)
            account, error = await async_check_credentials(self.hass, provider, credentials)
            if account is not None:
                result = await self._async_account_checked(provider, credentials, account)
                if not isinstance(result, str):
                    return result
                error = result

        return self._show_credentials_form(provider.key, provider, error, user_input)

    def _show_credentials_form(
        self,
        step_id: str,
        provider: type[ElectricityPricesProvider],
        error: str | None,
        suggested: dict[str, Any] | None = None,
    ) -> Any:
        """Show the form with the credentials of a price source."""
        schema = get_credentials_schema(provider)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors={"base": error} if error else None,
            description_placeholders={"provider": provider.name, **provider.setup_placeholders},
        )
