"""
The pages of the change of the price source of a home.

Where to, the login where the account is new, which home of the account, what changes, and the move itself.

The login and the services of exchange prices are the steps of the setup (credential_steps.py, exchange_flow.py). Home
Assistant keeps the texts of a home's dialog apart from those of the setup, so they are there a second time, which a test
keeps the same. Nothing is stored before the user confirms the move; until then closing the dialog leaves nothing behind.
The move itself runs on without the dialog (source_change.py).
"""

import asyncio
from functools import partial
from typing import TYPE_CHECKING, Any

import probatio

from custom_components.electricity_prices.api import PROVIDERS, ElectricityPricesExchangeProvider
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import (
    CONF_FEES_ANSWER,
    CONF_HOME,
    CONF_HOME_ID,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_PRICE_COMPONENTS,
    DOMAIN,
    LOGGER,
    SUBENTRY_TYPE_HOME,
)
from custom_components.electricity_prices.utils.currency import get_home_currency
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig, country_of
from custom_components.electricity_prices.utils.providers import find_provider, source_name
from custom_components.electricity_prices.utils.translations import async_load_translations
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData, ConfigSubentryFlow
from homeassistant.data_entry_flow import UnknownFlow
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.translation import async_get_translations

from .credential_steps import ElectricityPricesCredentialSteps, new_entry
from .exchange_flow import ElectricityPricesExchangeSteps
from .fees import ElectricityPricesFeesSteps, fees_missing
from .homes import get_home_error, home_option
from .schemas import CONF_CONFIRM_REPLACE, CONF_SOURCE_HOME, CONF_SOURCE_TARGET, get_home_schema, get_source_home_schema
from .source_change import (
    ElectricityPricesNewAccount,
    ElectricityPricesSourceNote,
    ElectricityPricesSourceTarget,
    async_check_prices,
    async_get_account,
    async_move_home,
    check_can_change,
    describe_change,
    describe_replaced,
    format_change,
    format_sources,
    is_moving,
    options_for_currency,
    targets_of,
)
from .validators import async_check_credentials

if TYPE_CHECKING:
    from asyncio import Task
    from collections.abc import Callable, Mapping

    from custom_components.electricity_prices.api import ElectricityPricesAccount, ElectricityPricesProvider
    from homeassistant.config_entries import ConfigEntry, SubentryFlowResult

    from .source_change import ElectricityPricesReplacedHome

# What the list of places to move to puts before the key of an entry or of a source
_ENTRY = "entry:"
_NEW = "new:"


class ElectricityPricesSourceChangeSteps(
    ElectricityPricesExchangeSteps,
    ElectricityPricesCredentialSteps,
    ElectricityPricesFeesSteps,
    ConfigSubentryFlow,
):
    """Move a home to another account or price source. Mixed into the flow of a home."""

    # The account chosen or signed in to
    _move_entry: ConfigEntry | None = None
    _new_account: ElectricityPricesNewAccount | None = None
    _move_targets: dict[str, ElectricityPricesSourceTarget]
    _target: ElectricityPricesSourceTarget | None = None
    _replaced: ElectricityPricesReplacedHome | None = None
    # What the page of the homes says about an account that could not be asked
    _targets_note = ""
    # Named when the move starts, after which the home is no longer where the flow was opened
    _result_placeholders: dict[str, str]
    # Goes on without the dialog, which only has the other one to watch it
    _move_task: Task[str] | None = None
    _watcher: Task[None] | None = None

    def __getattr__(self, name: str) -> Callable[..., Any]:
        """Offer the steps of every price source with a login and of its services."""
        step = name.removeprefix("async_step_")
        if step != name:
            if (provider := PROVIDERS.get(step)) and not provider.offers_zones:
                return partial(self._async_step_credentials, provider)
            if service_step := self.exchange_service_step(step):
                return service_step
        msg = f"{type(self).__name__!r} object has no attribute {name!r}"
        raise AttributeError(msg)

    @property
    def _moving_home(self) -> ElectricityPricesHomeConfig:
        """Return the home that is about to move."""
        return ElectricityPricesHomeConfig(self._get_entry(), self._get_reconfigure_subentry())

    def _move_placeholders(self, provider: type[ElectricityPricesProvider] | None = None) -> dict[str, str]:
        """Return the names of the present source and of the new one."""
        language = self._language
        placeholders = {"provider": self._moving_home.source_name(language)}
        if provider:
            placeholders["new_provider"] = source_name(provider, language)
        return placeholders

    async def _async_selector_texts(self) -> dict[str, str]:
        """Return the `selector` translations of the integration."""
        return await async_get_translations(self.hass, self._language, "selector", {DOMAIN})

    async def async_step_change_source(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Let the user say where to: an account that is set up, or a source to sign in to."""
        await async_load_translations(self.hass, self._language)
        errors: dict[str, str] = {}
        placeholders = self._move_placeholders()
        if user_input is not None:
            chosen: str = user_input[CONF_SOURCE_TARGET]
            self._move_entry, self._new_account, self._target, self._targets_note = None, None, None, ""
            if chosen.startswith(_NEW):
                provider = PROVIDERS[chosen.removeprefix(_NEW)]
                if provider.offers_zones:
                    return await self.async_step_change_source_zone()
                return await self._async_step_credentials(provider)
            entry = self.hass.config_entries.async_get_entry(chosen.removeprefix(_ENTRY))
            if (
                entry is None
                or (provider := find_provider(entry)) is None
                or entry.state is not ConfigEntryState.LOADED
            ):
                return self.async_abort(
                    reason="source_change_not_now", description_placeholders=self._move_placeholders()
                )
            account, error = await async_get_account(self.hass, entry, provider)
            if account is not None:
                return await self._async_offer_homes(provider, account, entry=entry, unanswered=error)
            errors = {"base": f"new_{error}" if error else "unknown"}
            placeholders = self._move_placeholders(provider)

        return self.async_show_form(
            step_id="change_source",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_SOURCE_TARGET): SelectSelector(
                        SelectSelectorConfig(options=await self._async_places(), mode=SelectSelectorMode.LIST)
                    )
                }
            ),
            errors=errors,
            description_placeholders=placeholders | {"note": await self._async_unavailable_note()},
        )

    async def _async_unavailable_note(self) -> str:
        """Name the accounts that are set up but cannot take a home right now."""
        own = self._get_entry()
        notes = [
            ElectricityPricesSourceNote(name=entry.title, why="source_unavailable")
            for entry in self.hass.config_entries.async_entries(DOMAIN, include_ignore=False)
            if entry is not own and find_provider(entry) and entry.state is not ConfigEntryState.LOADED
        ]
        if not notes:
            return ""
        return "\n\n" + "\n".join(format_sources(notes, await self._async_selector_texts()))

    async def _async_places(self) -> list[SelectOptionDict]:
        """Return the accounts that are set up, then every source to sign in to."""
        language = self._language
        texts = await self._async_selector_texts()
        own = self._get_entry()
        entries = [
            entry
            for entry in self.hass.config_entries.async_entries(DOMAIN, include_ignore=False)
            if find_provider(entry)
        ]
        places = [
            SelectOptionDict(value=f"{_ENTRY}{entry.entry_id}", label=entry.title)
            for entry in entries
            # An entry that is not loaded cannot take a home
            if entry is not own and entry.state is ConfigEntryState.LOADED
        ]
        set_up = {find_provider(entry) for entry in entries}
        another = texts[f"component.{DOMAIN}.selector.move_target.options.another"]
        for key, provider in PROVIDERS.items():
            name = source_name(provider, language)
            if provider is ElectricityPricesExchangeProvider:
                # There is one entry of exchange prices, which the list above has by its name
                if provider in set_up:
                    continue
            elif provider in set_up:
                name = another.format(source=name)
            places.append(SelectOptionDict(value=f"{_NEW}{key}", label=name))
        return places

    async def _async_account_checked(
        self, provider: type[ElectricityPricesProvider], credentials: dict[str, Any], account: ElectricityPricesAccount
    ) -> SubentryFlowResult | str:
        """Go on with the homes of the account that was signed in to, whether it is set up or not."""
        await async_load_translations(self.hass, self._language)
        await async_load_translations(self.hass, self.hass.config.language)
        title, unique_id, data = new_entry(provider, account, credentials, self.hass.config.language)
        placeholders = self._move_placeholders(provider)
        if existing := self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id):
            if existing is self._get_entry():
                return "same_account"
            # The new credentials are only for an entry whose own are refused
            _, error = await async_check_credentials(self.hass, provider, existing.data)
            renewed = credentials if error == "auth" else None
            if renewed is None and existing.state is not ConfigEntryState.LOADED:
                return self.async_abort(reason="source_change_not_now", description_placeholders=placeholders)
            return await self._async_offer_homes(provider, account, entry=existing, renewed=renewed)
        if not account.homes:
            return self.async_abort(reason="no_homes", description_placeholders={"provider": provider.name})
        new_account = ElectricityPricesNewAccount(title=title, unique_id=unique_id, data=data)
        return await self._async_offer_homes(provider, account, new_account=new_account)

    async def async_step_change_source_zone(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Choose the price zone of a home that moves to exchange prices, which have no entry yet."""
        if user_input is not None:
            self._zones = [user_input[CONF_HOME_ID]]
            self._reason = "service"
            self._credentials = {}
            return await self.async_step_exchange()

        country = country_of(self._moving_home.home) or self.hass.config.country or ""
        codes = sorted(ZONES, key=lambda code: (country not in ZONES[code].all_countries, code))
        return self.async_show_form(
            step_id="change_source_zone",
            data_schema=get_home_schema([home_option(ZONES[code].as_home()) for code in codes]),
            description_placeholders=self._move_placeholders(),
        )

    async def _async_finish_exchange(self) -> SubentryFlowResult:
        """Go on with the zone at exchange prices, once their services have what they need."""
        provider = ElectricityPricesExchangeProvider
        account, error = await self._async_exchange_account()
        if account is None:
            placeholders = {"provider": source_name(provider, self._language)}
            return self.async_abort(reason=error or "unknown", description_placeholders=placeholders)
        await async_load_translations(self.hass, self.hass.config.language)
        title, unique_id, data = new_entry(provider, account, self._credentials, self.hass.config.language)
        if self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id):
            return self.async_abort(
                reason="source_account_added", description_placeholders=self._move_placeholders(provider)
            )
        new_account = ElectricityPricesNewAccount(title=title, unique_id=unique_id, data=data)
        zone = (self._zones or [])[0]
        self._target = next(
            target for target in targets_of(provider, account, new_account=new_account) if target.home.id == zone
        )
        return await self.async_step_change_source_confirm()

    async def _async_exchange_account(self) -> tuple[ElectricityPricesAccount | None, str | None]:
        """Return the account of exchange prices with the services chosen."""
        return await async_check_credentials(self.hass, ElectricityPricesExchangeProvider, self._credentials)

    async def _async_offer_homes(
        self,
        provider: type[ElectricityPricesProvider],
        account: ElectricityPricesAccount,
        *,
        entry: ConfigEntry | None = None,
        new_account: ElectricityPricesNewAccount | None = None,
        renewed: dict[str, Any] | None = None,
        unanswered: str | None = None,
    ) -> SubentryFlowResult:
        """Offer the homes of the chosen account, or go straight on where there is only one."""
        self._move_entry, self._new_account = entry, new_account
        targets = targets_of(provider, account, entry=entry, new_account=new_account, renewed=renewed)
        if not targets:
            return self.async_abort(reason="no_homes", description_placeholders={"provider": provider.name})
        self._move_targets = {target.home.id: target for target in targets}
        if unanswered:
            note = ElectricityPricesSourceNote(
                name=source_name(provider, self._language), why=unanswered, last_known=True
            )
            self._targets_note = "\n\n" + "\n".join(format_sources([note], await self._async_selector_texts()))
        elif len(targets) == 1 and not provider.offers_zones and get_home_error(targets[0].home) is None:
            self._target = targets[0]
            return await self.async_step_change_source_confirm()
        return await self.async_step_change_source_home()

    async def async_step_change_source_home(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Let the user choose the home of the account to move to."""
        errors: dict[str, str] = {}
        provider = next(iter(self._move_targets.values())).provider
        placeholders = self._move_placeholders(provider) | {"note": self._targets_note, "homes": ""}
        if user_input is not None:
            target = self._move_targets[user_input[CONF_SOURCE_HOME]]
            if error := get_home_error(target.home):
                errors = {CONF_SOURCE_HOME: error}
                placeholders |= {"provider": placeholders["new_provider"], "homes": target.home.name or ""}
            else:
                self._target = target
                return await self.async_step_change_source_confirm()

        texts = await self._async_selector_texts()
        options = [
            SelectOptionDict(
                value=key, label=home_option(target.home, texts, self._replace_note(texts, target))["label"]
            )
            for key, target in self._move_targets.items()
        ]
        return self.async_show_form(
            step_id="change_source_home",
            data_schema=get_source_home_schema(options),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _replace_note(self, texts: Mapping[str, str], target: ElectricityPricesSourceTarget) -> str:
        """Return the note on a home that choosing it would replace."""
        if target.entry is None or target.replaces is None or target.replaces not in target.entry.subentries:
            return ""
        note = texts[f"component.{DOMAIN}.selector.move_source.options.set_up"]
        return f" {note.format(title=target.entry.subentries[target.replaces].title)}"

    async def async_step_change_source_confirm(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Say what changes with the new source, then move the home."""
        entry = self._get_entry()
        target = self._target
        assert target is not None
        placeholders = self._move_placeholders(target.provider)
        errors: dict[str, str] = {}
        subentry_id = self._get_reconfigure_subentry().subentry_id

        running = "source_change_running" if is_moving(self.hass, entry, target) else None
        if reason := running or check_can_change(self.hass, entry, subentry_id, target):
            return self.async_abort(reason=reason, description_placeholders=placeholders)
        replaced = (
            describe_replaced(self.hass, target.entry, target.replaces) if target.entry and target.replaces else None
        )
        if user_input is not None:
            if replaced and replaced.lost != (self._replaced and self._replaced.lost):
                errors = {"base": "source_replaced_changed"}
            elif replaced and not user_input.get(CONF_CONFIRM_REPLACE):
                errors = {CONF_CONFIRM_REPLACE: "confirm_replace_required"}
            elif error := await async_check_prices(self.hass, target):
                errors = {"base": error}
            else:
                return await self._async_move_home_or_ask_fees(target)

        self._replaced = replaced
        change = describe_change(self.hass, entry, subentry_id, target)
        schema = {probatio.Required(CONF_CONFIRM_REPLACE, default=False): BooleanSelector()} if replaced else {}
        return self.async_show_form(
            step_id="change_source_confirm",
            data_schema=probatio.Schema(schema),
            errors=errors,
            description_placeholders=placeholders
            | {
                "home": self._moving_home.title,
                "changes": format_change(
                    change, await self._async_selector_texts(), entry, target, self._language, replaced
                ),
            },
        )

    async def _async_move_home_or_ask_fees(self, target: ElectricityPricesSourceTarget) -> SubentryFlowResult:
        """Move the home, after asking for fees and taxes where the new source leaves them out and none are entered."""
        home_config = self._moving_home
        options = home_config.options
        place = target.home.as_dict(include_raw=False)
        if not fees_missing(options, target.price_basis):
            return await self._async_move_home({})
        texts = await self._async_selector_texts()
        note = texts[f"component.{DOMAIN}.selector.fees.options.move"]
        self._fees_note = "\n\n" + note.format(new_provider=source_name(target.provider, self._language))
        home = ConfigSubentryData(
            subentry_type=SUBENTRY_TYPE_HOME,
            title=home_config.title,
            unique_id=None,
            data={
                CONF_HOME: place,
                # The display unit of the old currency need not suit the new one
                CONF_OPTIONS: options_for_currency(
                    options, get_home_currency(self._get_entry(), home_config), target.currency
                ),
            },
        )
        return await self._async_ask_fees(target.provider, [home])

    async def _async_move_home(self, options: Mapping[str, Any]) -> SubentryFlowResult:
        """Move the home to the chosen account, with the given options on top of its own."""
        answers = {
            key: options[key]
            for key in (CONF_PRICE_COMPONENTS, CONF_HOURLY_BILLING, CONF_FEES_ANSWER)
            if key in options
        }
        entry = self._get_entry()
        subentry_id = self._get_reconfigure_subentry().subentry_id
        target = self._target
        assert target is not None
        # Kept from here on: the home leaves the entry of the flow
        self._result_placeholders = self._move_placeholders(target.provider)
        self._move_task = self.hass.async_create_task(
            self._async_run_move(entry, subentry_id, target, answers), eager_start=False
        )
        return await self.async_step_change_source_progress()

    async def async_step_change_source_progress(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Move the home while the user waits."""
        task = self._move_task
        assert task is not None
        if not task.done():
            if self._watcher is None:
                self._watcher = self.hass.async_create_task(self._async_watch(task))
            return self.async_show_progress(
                step_id="change_source_progress",
                progress_action="change_source",
                progress_task=self._watcher,
                description_placeholders=self._result_placeholders,
            )
        return self.async_show_progress_done(next_step_id="change_source_result")

    async def _async_watch(self, task: Task[str]) -> None:
        """
        Wait for the move.

        Home Assistant cancels this when the user closes the dialog. The move itself has to come to its end.
        """
        await asyncio.wait([task])

    async def async_step_change_source_result(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Say how the move ended."""
        assert self._move_task is not None
        return self.async_abort(reason=await self._move_task, description_placeholders=self._result_placeholders)

    async def _async_run_move(
        self, entry: ConfigEntry, subentry_id: str, target: ElectricityPricesSourceTarget, answers: dict[str, Any]
    ) -> str:
        """Move the home, and leave a notice if it did not work and nobody is there any more to read it."""
        title = entry.subentries[subentry_id].title
        try:
            reason = await async_move_home(self.hass, entry, subentry_id, target, answers, self._replaced)
        except Exception:
            LOGGER.exception("The change of the price source could not be brought to an end")
            reason = "source_change_failed"
        if reason and self._is_closed():
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"source_change_{subentry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="source_change_failed",
                translation_placeholders={**self._result_placeholders, "home": title},
            )
        return reason or "source_changed"

    def _is_closed(self) -> bool:
        """Return whether the user closed the dialog, for which the frontend deletes the flow."""
        try:
            self.hass.config_entries.subentries.async_get(self.flow_id)
        except UnknownFlow:
            return True
        return False
