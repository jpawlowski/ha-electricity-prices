"""
The steps that take over a setup of the integration `tibber_prices`.

The user sees what moves and what to change by hand before anything happens. The move itself is part of the setup of the
account's entry (see utils/takeover/move.py). For a new account that needs the entry, which a second flow creates, so
that this one can show the progress and the result.
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.api import ElectricityPricesTibberProvider
from custom_components.electricity_prices.api.tibber.provider import CREDENTIAL_TOKEN
from custom_components.electricity_prices.const import DOMAIN, LOGGER
from custom_components.electricity_prices.utils.takeover import (
    async_abandon_takeover,
    async_find_references,
    async_get_texts,
    async_take_over_into,
    find_old_accounts,
    format_homes,
    format_problems,
    format_references,
    has_taken_over,
    takeover_entry,
)
from homeassistant.config_entries import SOURCE_IMPORT, ConfigFlow, ConfigFlowResult
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import SelectOptionDict, SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .homes import get_home_error
from .schemas import get_credentials_schema
from .validators import async_check_credentials

if TYPE_CHECKING:
    from asyncio import Task

    from custom_components.electricity_prices.api import ElectricityPricesHome
    from custom_components.electricity_prices.utils.takeover import ElectricityPricesOldAccount
    from homeassistant.config_entries import ConfigEntry

CONF_ACCOUNT = "account"


class ElectricityPricesTakeoverSteps(ConfigFlow):
    """Steps of the config flow for a takeover. Mixed into the handler."""

    _old_account: ElectricityPricesOldAccount
    _token: str
    _homes: dict[str, ElectricityPricesHome]
    _takeover_task: Task[str] | None = None

    def offers_takeover(self) -> bool:
        """Return whether the old integration has homes that are not here yet."""
        return bool(find_old_accounts(self.hass))

    async def async_step_takeover(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Let the user choose the account, if there are several, and see whether it can be taken over."""
        accounts = {account.account_id or "": account for account in find_old_accounts(self.hass)}
        if not accounts:
            return self.async_abort(reason="takeover_nothing")
        chosen = user_input[CONF_ACCOUNT] if user_input else next(iter(accounts)) if len(accounts) == 1 else None
        if chosen not in accounts:
            return self.async_show_form(step_id="takeover", data_schema=_get_accounts_schema(accounts))
        self._old_account = accounts[chosen]
        if not self._old_account.can_be_taken_over:
            return await self._async_abort_blocked()
        return await self._async_try_tokens(self._known_tokens())

    async def _async_abort_blocked(self) -> ConfigFlowResult:
        problems = format_problems(self._old_account, await async_get_texts(self.hass))
        return self.async_abort(reason="takeover_blocked", description_placeholders={"problems": problems})

    def _known_tokens(self) -> list[str]:
        """Return the access tokens to try, that of the account here first."""
        target = self._old_account.target
        own = [target.data[CREDENTIAL_TOKEN]] if target and target.data.get(CREDENTIAL_TOKEN) else []
        return list(dict.fromkeys([*own, *self._old_account.tokens]))

    async def _async_try_tokens(self, tokens: Sequence[str], *, entered: bool = False) -> ConfigFlowResult:
        """Go on with the first access token that Tibber takes for this account, or ask for another one."""
        error = None
        for token in tokens:
            credentials = {CREDENTIAL_TOKEN: token}
            account, error = await async_check_credentials(self.hass, ElectricityPricesTibberProvider, credentials)
            if account is not None and account.id == self._old_account.account_id:
                self._token = token
                self._homes = {home.id: home for home in account.homes}
                return await self.async_step_takeover_preview()
            if account is not None:
                error = "wrong_account"
            elif error != "auth":
                return self.async_abort(reason="takeover_no_connection")
        return self._show_token_form(error if entered else None)

    async def async_step_takeover_token(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for an access token, because Tibber takes none of those the old integration has."""
        if user_input is None:
            return self._show_token_form(None)
        return await self._async_try_tokens([user_input[CREDENTIAL_TOKEN]], entered=True)

    def _show_token_form(self, error: str | None) -> ConfigFlowResult:
        provider = ElectricityPricesTibberProvider
        return self.async_show_form(
            step_id="takeover_token",
            data_schema=get_credentials_schema(provider),
            errors={"base": error} if error else None,
            description_placeholders={"provider": provider.name, **provider.setup_placeholders},
        )

    async def async_step_takeover_preview(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show what moves, what does not, and what to change by hand."""
        if user_input is not None:
            return await self.async_step_takeover_confirm()
        texts = await async_get_texts(self.hass)
        references = await async_find_references(self.hass)
        without_prices = [
            home_id
            for old in self._old_account.homes
            if (home := self._homes.get(home_id := old.entry.data["home_id"])) is None or get_home_error(home)
        ]
        return self.async_show_form(
            step_id="takeover_preview",
            data_schema=probatio.Schema({}),
            description_placeholders={
                "homes": format_homes(self._old_account, without_prices, texts),
                "count": str(len({(item.place, item.owner) for item in references.found})),
                "changes": format_references(references, texts),
            },
        )

    async def async_step_takeover_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Advise a backup, then start."""
        if user_input is None:
            return self.async_show_form(
                step_id="takeover_confirm",
                data_schema=probatio.Schema({}),
                description_placeholders={"backup_url": "/config/backup"},
            )
        return await self.async_step_takeover_progress()

    async def async_step_takeover_progress(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Take the homes over while the user waits."""
        if self._takeover_task is None:
            self._takeover_task = self.hass.async_create_task(self._async_take_over())
        if not self._takeover_task.done():
            return self.async_show_progress(
                step_id="takeover_progress", progress_action="takeover", progress_task=self._takeover_task
            )
        return self.async_show_progress_done(next_step_id="takeover_result")

    async def async_step_takeover_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Say how it ended."""
        reason = "takeover_failed"
        if self._takeover_task is not None:
            try:
                reason = await self._takeover_task
            except Exception:
                LOGGER.exception("Unexpected exception")
        if reason == "takeover_blocked":
            return await self._async_abort_blocked()
        changes = ""
        if reason == "takeover_successful":
            changes = format_references(await async_find_references(self.hass), await async_get_texts(self.hass))
        return self.async_abort(reason=reason, description_placeholders={"changes": changes})

    async def _async_take_over(self) -> str:
        """Take the homes over and return the reason to end the flow with."""
        # Since the page opened, the old integration may have changed
        current = {account.account_id: account for account in find_old_accounts(self.hass)}
        account = current.get(self._old_account.account_id)
        if account is None:
            return "takeover_nothing"
        self._old_account = account
        if not account.can_be_taken_over:
            return "takeover_blocked"

        entry = account.target
        try:
            if entry is None:
                entry = await self._async_create_takeover_entry(account)
            else:
                data = {**entry.data, CREDENTIAL_TOKEN: self._token}
                self.hass.config_entries.async_update_entry(entry, data=data)
                await async_take_over_into(self.hass, entry, account, self._homes)
        except HomeAssistantError:
            LOGGER.exception("The homes could not be taken over")
        if entry is None:
            return "takeover_failed"
        if has_taken_over(entry, account):
            return "takeover_successful"
        return "takeover_failed" if await async_abandon_takeover(self.hass, entry, account) else "takeover_unfinished"

    async def _async_create_takeover_entry(self, account: ElectricityPricesOldAccount) -> ConfigEntry | None:
        """Create the entry of the account, whose setup takes the homes over."""
        data, subentries = takeover_entry(account, token=self._token, homes=self._homes)
        name = ElectricityPricesTibberProvider.name
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_IMPORT},
            data={
                "title": f"{name} ({account.name})" if account.name else name,
                "unique_id": account.unique_id,
                "data": data,
                "subentries": subentries,
            },
        )
        return result.get("result")

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Create the entry for a takeover that another flow has prepared."""
        await self.async_set_unique_id(import_data["unique_id"])
        self._abort_if_unique_id_configured(description_placeholders={"provider": ElectricityPricesTibberProvider.name})
        return self.async_create_entry(
            title=import_data["title"], data=import_data["data"], subentries=import_data["subentries"]
        )


def _get_accounts_schema(accounts: dict[str, ElectricityPricesOldAccount]) -> probatio.Schema:
    """Return the form to choose an account, each named with its homes."""
    options = [
        SelectOptionDict(
            value=key,
            label=f"{account.name or key}: {', '.join(home.name for home in account.homes)}",
        )
        for key, account in accounts.items()
    ]
    selector = SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST))
    return probatio.Schema({probatio.Required(CONF_ACCOUNT): selector})
