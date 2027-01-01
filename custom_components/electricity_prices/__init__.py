"""
Custom integration to integrate electricity_prices with Home Assistant.

For more details about this integration, please refer to
https://github.com/jpawlowski/ha-electricity-prices
"""

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import STORAGE_DIR, Store
from homeassistant.loader import async_get_loaded_integration

from .const import (
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    CONF_VIRTUAL_TIME_OFFSET_HOURS,
    CONF_VIRTUAL_TIME_OFFSET_MINUTES,
    CONF_VIRTUAL_TIME_OFFSET_MODE,
    CONF_VIRTUAL_TIME_OFFSET_YEARS,
    DOMAIN,
    LOGGER,
)
from .coordinator import STORAGE_VERSION, ElectricityPricesDataUpdateCoordinator
from .coordinator.battery import ElectricityPricesBatteryCoordinator
from .coordinator.forecast_store import async_forget_forecasts
from .coordinator.interval_pool import (
    ElectricityPricesIntervalPool,
    async_load_pool_state,
    async_remove_pool_storage,
    async_save_pool_state,
)
from .coordinator.repairs import async_set_rejected_issue, rejected_issue_id
from .coordinator.shared_prices import ElectricityPricesSharedPrices
from .data import ElectricityPricesData, ElectricityPricesHomeData
from .entity_utils.constant_price import async_enable_for_varying_price
from .entity_utils.device import build_device_info
from .frontend import async_register_frontend
from .logic.price.level import LEVEL_WINDOW
from .service_actions import async_setup_services
from .time_travel import (
    build_log_prefix,
    entry_log,
    is_time_travel_subentry,
    iter_time_travel_subentries,
    subentry_storage_id,
)
from .utils.appliance_runs import async_forget_appliance_runs, async_setup_appliance_runs
from .utils.automation_memory import async_forget_automation_memory, async_setup_automation_memory
from .utils.battery_config import iter_batteries
from .utils.blueprints import async_forget_blueprints, async_install_selected, async_reload_automations
from .utils.home_config import home_config_of_view, iter_home_configs
from .utils.log_adapter import ElectricityPricesLogAdapter
from .utils.providers import create_provider, find_provider
from .utils.registry_move import finish_interrupted_moves
from .utils.takeover import ElectricityPricesTakeover, conclude_takeover, prepare_takeover, resume_takeovers
from .utils.translations import async_load_translations

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.config_entries import ConfigSubentry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

    from .api import ElectricityPricesPriceSource, ElectricityPricesProvider
    from .data import ElectricityPricesConfigEntry
    from .utils.home_config import ElectricityPricesHomeConfig

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.SWITCH,
]

# Their entities restore the settings that the periods are calculated with
SETTING_PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SWITCH]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the dashboard cards, the service actions and the selected blueprints."""
    await async_register_frontend(hass)
    await async_setup_automation_memory(hass)
    await async_setup_appliance_runs(hass)
    async_setup_services(hass)
    # Before any entry is set up, which would create the entities of a copy a second time
    finish_interrupted_moves(hass)
    resume_takeovers(hass)
    if await async_install_selected(hass):
        async_at_started(hass, async_reload_automations)

    return True


def _create_entry_provider(hass: HomeAssistant, entry: ConfigEntry) -> ElectricityPricesProvider:
    """
    Set up the price source of this entry with the entry's own credentials.

    Those of another entry belong to another account and never stand in.

    Raises:
        ConfigEntryError: If the entry is of a price source that does not exist
        ConfigEntryAuthFailed: If the entry lacks credentials

    """
    provider = find_provider(entry)
    if provider is None:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="source_gone",
            translation_placeholders={"title": entry.title},
        )
    if provider.lacks_credentials(entry.data):
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key="missing_access_token",
            translation_placeholders={"title": entry.title},
        )
    return create_provider(
        provider,
        entry.data,
        session=async_get_clientsession(hass),
        integration=async_get_loaded_integration(hass, entry.domain),
    )


def _create_price_source(
    hass: HomeAssistant, entry: ConfigEntry, provider: ElectricityPricesProvider
) -> ElectricityPricesPriceSource:
    """Return where the homes and views of the entry get their prices: shared for a source with price zones."""
    if not provider.offers_zones:
        return provider
    return ElectricityPricesSharedPrices(
        provider,
        # Not a task of the entry: unloading it would cancel a request that a running action still waits for
        lambda request: hass.async_create_background_task(request, f"{DOMAIN}_shared_prices"),
    )


# https://developers.home-assistant.io/docs/config_entries_index/#setting-up-an-entry
async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> bool:
    """Set up this integration using UI."""
    LOGGER.debug("[electricity_prices] async_setup_entry called for entry_id=%s", entry.entry_id)

    # Entities read their descriptions and the attribution synchronously from this cache
    await async_load_translations(hass, hass.config.language or "en")

    prepare_takeover(hass, entry)
    integration = async_get_loaded_integration(hass, entry.domain)

    provider = _create_entry_provider(hass, entry)
    provider.rejected_listener = partial(async_set_rejected_issue, hass, entry.entry_id)
    await _async_clean_up_removed_homes(hass, entry)
    price_source = _create_price_source(hass, entry, provider)

    # Each home and each time-travel view gets a coordinator and a pool of its own; a view
    # runs on a shifted clock (see time_travel.py).
    homes = {
        home_config.subentry_id: await _async_create_home_data(hass, entry, home_config, price_source)
        for home_config in iter_home_configs(entry)
    }
    views = {
        view.subentry_id: await _async_create_home_data(hass, entry, home_config, price_source, view)
        for view in iter_time_travel_subentries(entry)
        if (home_config := home_config_of_view(entry, view))
    }
    entry.runtime_data = ElectricityPricesData(
        provider=provider,
        price_source=price_source,
        integration=integration,
        homes=homes,
        views=views,
        # As they were at setup: the batteries start later, and a change meanwhile has to be noticed
        battery_configs={
            battery.subentry_id: _view_setup_config(battery)
            for battery in iter_batteries(entry)
            if home_config_of_view(entry, battery)
        },
    )

    # Reload when a home or view is added, removed or reconfigured - each one owns a
    # coordinator and a set of entities that are wired up during setup. Fetching takes a
    # while, so this listens from here on and looks once for a change that came before.
    entry.async_on_unload(entry.add_update_listener(_async_handle_subentry_change))
    await _async_handle_subentry_change(hass, entry)

    for home in homes.values():
        await home.coordinator.async_restore_forecast()
    await _async_first_refresh(list(homes.values()))
    # Independent of the prices, so also for a home whose first update failed
    for home in homes.values():
        home.coordinator.async_start_wind_sun()

    # A view must never block setup of the homes: a view of a date the source has no
    # data for is a broken view, not a broken integration.
    for view in views.values():
        await view.coordinator.async_refresh()

    # Home Assistant refuses devices and entities for a home or view that was removed meanwhile,
    # and the device of a view needs that of its home
    for subentry_id in homes.keys() - entry.subentries.keys():
        await homes.pop(subentry_id).coordinator.async_shutdown()
    for subentry_id, view in list(views.items()):
        if subentry_id not in entry.subentries or view.coordinator.home_config.subentry_id not in homes:
            await views.pop(subentry_id).coordinator.async_shutdown()

    # Not earlier: whatever keeps a home from having prices here must leave the old integration as it is
    takeover = ElectricityPricesTakeover(hass, entry)
    await takeover.async_run()

    # What may have entities by the time something fails
    begun: list[Platform] = []
    try:
        # View devices link to the home device by its ID, so it must exist before any
        # platform builds their DeviceInfo.
        for home in homes.values():
            dr.async_get(hass).async_get_or_create_from_info(
                config_entry_id=entry.entry_id,
                config_subentry_id=home.subentry_id,
                device_info=build_device_info(home.coordinator),
            )

        # Before the other platforms, or their entities would first show periods without the restored settings,
        # which automations take for a change
        begun = SETTING_PLATFORMS
        await hass.config_entries.async_forward_entry_setups(entry, SETTING_PLATFORMS)
        for home in entry.runtime_data.homes_and_views():
            if home.coordinator.get_active_overrides():
                await home.coordinator.async_handle_config_override_update()
        _create_batteries(hass, entry)
        begun = PLATFORMS
        await hass.config_entries.async_forward_entry_setups(
            entry, [platform for platform in PLATFORMS if platform not in SETTING_PLATFORMS]
        )
        takeover.check_entities(entry.runtime_data.offered)
        _start_batteries(hass, entry)
    except BaseException as err:
        if takeover.has_moved:
            entry_log(entry, LOGGER).exception("Setting up the homes that were taken over failed, they go back")
            # Unloads what has begun, as entities in use cannot go back
            await takeover.async_give_up(err, begun)
        if begun:
            # Home Assistant unloads no platforms of a setup that failed, and refuses to set up a loaded one again
            await hass.config_entries.async_unload_platforms(entry, SETTING_PLATFORMS)
        raise
    if takeover.needs_conclusion:
        conclude_takeover(hass, entry)

    # A new contract or a new price component can make the price vary at any time
    for running in entry.runtime_data.homes_and_views():
        entry.async_on_unload(
            running.coordinator.async_add_listener(partial(async_enable_for_varying_price, hass, entry))
        )
    async_enable_for_varying_price(hass, entry)

    return True


def _create_batteries(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """Create every battery whose home runs, for the sensors to find."""
    for subentry in iter_batteries(entry):
        if (home_config := home_config_of_view(entry, subentry)) is None:
            continue
        if (home := entry.runtime_data.homes.get(home_config.subentry_id)) is None:
            continue
        battery = ElectricityPricesBatteryCoordinator(hass, entry, subentry, home.coordinator)
        entry.runtime_data.batteries[subentry.subentry_id] = battery


def _start_batteries(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """
    Plan every battery from here on.

    The first plan reads weeks of statistics and may wait for a solar forecast, so the setup does not wait for it.
    """
    for battery in entry.runtime_data.batteries.values():
        entry.async_on_unload(battery.async_stop)
        battery.async_start()
        entry.async_create_background_task(hass, battery.async_refresh(), f"{DOMAIN}_battery_first_plan")


async def _async_first_refresh(homes: list[ElectricityPricesHomeData]) -> None:
    """
    Fetch the prices of all homes for the first time.

    A home that fails must not take the others down: its entities are unavailable until a later update succeeds.

    Raises:
        ConfigEntryAuthFailed: If the price source rejects the credentials, which all homes share
        ConfigEntryNotReady: If every home failed

    """
    failures: dict[str, ConfigEntryNotReady] = {}
    for home in homes:
        try:
            await home.coordinator.async_config_entry_first_refresh()
        except ConfigEntryNotReady as err:
            failures[home.subentry_id] = err

        # Which entities exist depends on whether the subscription has started
        home.coordinator.lock_entity_phase()

    if failures and len(failures) == len(homes):
        raise next(iter(failures.values()))
    for home in homes:
        if home.subentry_id in failures:
            home.coordinator.log.for_logger(LOGGER).warning("No prices for this home yet, will retry")


async def _async_clean_up_removed_homes(hass: HomeAssistant, entry: ElectricityPricesConfigEntry) -> None:
    """
    Remove what homes that are gone left behind.

    Home Assistant knows no dependency between subentries, so the time-travel views of a home stay when it is
    removed. Doing this during setup also covers a home that was removed while the entry was not loaded.
    """
    for view in (*iter_time_travel_subentries(entry), *iter_batteries(entry)):
        if home_config_of_view(entry, view) is None:
            entry_log(entry, LOGGER).info("Removing %s %s, its home is gone", view.subentry_type, view.subentry_id)
            hass.config_entries.async_remove_subentry(entry, view.subentry_id)

    for subentry_id in await hass.async_add_executor_job(_stored_subentry_ids, hass, entry.entry_id):
        if subentry_id not in entry.subentries:
            await _async_remove_storage(hass, entry.entry_id, subentry_id)


def _stored_subentry_ids(hass: HomeAssistant, entry_id: str) -> set[str]:
    """Return the subentries of an entry that have stored something. Reads the disk."""
    prefix = subentry_storage_id(entry_id, "")
    files = Path(hass.config.path(STORAGE_DIR)).glob(f"{DOMAIN}.*")
    # Home Assistant keeps an unreadable file under a name with a further dot, for the user to look at
    return {subentry_id for file in files if (subentry_id := file.name.partition(prefix)[2]) and "." not in subentry_id}


async def _async_create_interval_pool(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
    home_config: ElectricityPricesHomeConfig,
    price_source: ElectricityPricesPriceSource,
    view: ConfigSubentry | None = None,
) -> ElectricityPricesIntervalPool:
    """
    Create or restore the interval pool for a coordinator.

    Each coordinator gets its own pool with its own storage. Sharing a pool
    is not an option because the pool's garbage collector protects the window
    around *its* notion of today - a shared pool would have the live coordinator
    evicting the historical window and vice versa.

    Args:
        hass: HomeAssistant instance.
        entry: The config entry the pool belongs to.
        home_config: The home whose prices the pool holds.
        price_source: Where to fetch intervals from.
        view: Time-travel view the pool belongs to, or None for the home itself.

    Returns:
        A ready-to-use interval pool.

    """
    home_id = home_config.home_id
    storage_id = subentry_storage_id(entry.entry_id, view.subentry_id if view else home_config.subentry_id)
    log = ElectricityPricesLogAdapter(LOGGER, build_log_prefix(home_config.key, view))
    # Levels compare with the 72 hours before; one day more, because a local day in spring has 23 hours
    history_days = LEVEL_WINDOW.days + 1

    def wants_history() -> bool:
        return (
            not home_config.provider.states_levels
            or home_config.price_model(hass.config.country).changes_price
            or home_config.bills_hourly
        )

    pool_state = await async_load_pool_state(hass, storage_id)
    if pool_state:
        restored = ElectricityPricesIntervalPool.from_dict(
            pool_state,
            provider=price_source,
            hass=hass,
            entry_id=storage_id,
            config_entry=entry,
            log=log,
            history_days=history_days,
            wants_history=wants_history,
        )
        if restored is not None:
            log.debug("Interval pool restored from storage (auto-save enabled)")
            return restored

        # Old multi-home format or corrupted → create new pool
        log.info(
            "Interval pool storage invalid/corrupted, creating new pool (will rebuild from API)",
        )
    else:
        log.debug("Created new interval pool (auto-save enabled)")

    return ElectricityPricesIntervalPool(
        home_id=home_id,
        provider=price_source,
        hass=hass,
        entry_id=storage_id,
        config_entry=entry,
        log=log,
        history_days=history_days,
        wants_history=wants_history,
    )


async def _async_create_home_data(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
    home_config: ElectricityPricesHomeConfig,
    price_source: ElectricityPricesPriceSource,
    view: ConfigSubentry | None = None,
) -> ElectricityPricesHomeData:
    """Create the coordinator and the interval pool of a home, or of a time-travel view of it."""
    pool = await _async_create_interval_pool(hass, entry, home_config, price_source, view)
    coordinator = ElectricityPricesDataUpdateCoordinator(
        hass=hass,
        config_entry=entry,
        home_config=home_config,
        provider=price_source,
        interval_pool=pool,
        view=view,
    )
    # CRITICAL: Load cache BEFORE first refresh to ensure user_data is available
    # for metadata sensors (grid_company, estimated_annual_consumption, etc.)
    # This prevents sensors from being marked as "unavailable" on first setup
    await coordinator.load_cache()

    if view is not None:
        coordinator.log.for_logger(LOGGER).debug(
            "Time-travel view set up: %s, headless=%s, showing %s",
            coordinator.time_shift.describe(),
            coordinator.headless,
            coordinator.time.now().isoformat(),
        )
    subentry_id = coordinator.subentry_id
    return ElectricityPricesHomeData(
        coordinator=coordinator,
        interval_pool=pool,
        subentry_id=subentry_id,
        config=_view_setup_config(view) if view else _home_setup_config(home_config),
    )


def _view_setup_config(view: ConfigSubentry) -> dict[str, Any]:
    """Return a copy of what the coordinator, device and entities of a time-travel view are built from."""
    return {"title": view.title, **view.data}


def _home_setup_config(home_config: ElectricityPricesHomeConfig) -> dict[str, Any]:
    """
    Return what the device and entities of a home are built from.

    Its other settings are left out: its coordinator applies them without a reload.
    """
    return {
        "title": home_config.title,
        "has_feed_in": home_config.feed_in_model is not None,
        "forecast_server": home_config.forecast_server,
        "wind_sun": home_config.wind_sun_enabled,
    }


async def _async_remove_storage(hass: HomeAssistant, entry_id: str, subentry_id: str) -> None:
    """Remove what the coordinator and the interval pool of a home or a time-travel view stored."""
    storage_id = subentry_storage_id(entry_id, subentry_id)
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{storage_id}").async_remove()
    await async_remove_pool_storage(hass, storage_id)


async def _async_handle_subentry_change(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> None:
    """
    Reload the entry when its homes or time-travel views changed.

    Adding, removing, renaming or reconfiguring one changes which coordinators,
    devices and entities must exist, which can only be applied by a full setup.
    The settings of a home are handled in-place by the coordinator and must not
    reload, except turning the feed-in price, the price forecast or wind and sun on or
    off and asking another forecast server. So this compares what setup
    built from against how it is now.
    """
    if entry.runtime_data is None:
        return

    current = {home.subentry_id: _home_setup_config(home) for home in iter_home_configs(entry)}
    # A view without its home is not set up, so it must not count as a change every time
    current |= {
        subentry_id: _view_setup_config(subentry)
        for subentry_id, subentry in entry.subentries.items()
        if is_time_travel_subentry(subentry) and home_config_of_view(entry, subentry)
    }
    current |= {
        battery.subentry_id: _view_setup_config(battery)
        for battery in iter_batteries(entry)
        if home_config_of_view(entry, battery)
    }
    active = {home.subentry_id: home.config for home in entry.runtime_data.homes_and_views()}
    active |= entry.runtime_data.battery_configs

    if current == active:
        return

    entry_log(entry, LOGGER).debug("Homes or time-travel views changed, reloading entry")
    hass.config_entries.async_schedule_reload(entry.entry_id)


def _is_storage_obsolete(entry: ElectricityPricesConfigEntry, home: ElectricityPricesHomeData) -> bool:
    """
    Return whether nothing will read what a home or a view has stored again.

    That is so once its subentry is gone, or once the offset of a view moved: it now points at a different stretch of
    history. The cached window would not be wrong, as the pool is keyed by timestamp, but dead weight.
    """
    subentry = entry.subentries.get(home.subentry_id)
    return subentry is None or _offset_signature(home.config) != _offset_signature(subentry.data)


def _offset_signature(data: Mapping[str, Any]) -> tuple[Any, ...]:
    """
    Return the part of a view's configuration that decides which data it needs.

    Toggling headless or tomorrow realism changes how the view presents its data,
    not which data it holds - those must not throw the cache away.
    """
    return (
        data.get(CONF_VIRTUAL_TIME_OFFSET_MODE),
        data.get(CONF_VIRTUAL_TIME_OFFSET_DAYS),
        data.get(CONF_VIRTUAL_TIME_OFFSET_YEARS),
        data.get(CONF_VIRTUAL_TIME_OFFSET_HOURS),
        data.get(CONF_VIRTUAL_TIME_OFFSET_MINUTES),
    )


async def async_unload_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> bool:
    """Unload a config entry."""
    # An entry being disabled is not the same as a reload or a restart: it may
    # stay off for weeks, and whatever is cached now would be stale on the way
    # back in. Home Assistant sets disabled_by before unloading, which is what
    # lets us tell the two apart. Reload/restart keep the cache - that is what
    # the persistent store exists for.
    being_disabled = entry.disabled_by is not None
    log = entry_log(entry, LOGGER)

    running = entry.runtime_data.homes_and_views() if entry.runtime_data is not None else []

    # Save the interval pools before unloading
    for home in running:
        storage_id = subentry_storage_id(entry.entry_id, home.subentry_id)
        if being_disabled:
            await async_remove_pool_storage(hass, storage_id)
            log.debug("Entry disabled, interval pool storage %s dropped", storage_id)
        elif not _is_storage_obsolete(entry, home):
            await async_save_pool_state(hass, storage_id, home.interval_pool.to_dict())
            log.debug("Interval pool state %s saved on unload", storage_id)

        # Shutdown interval pool (cancels background tasks)
        await home.interval_pool.async_shutdown()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        for home in running:
            await home.coordinator.async_shutdown()
            # After shutdown, not before: async_shutdown() writes the cache one last
            # time, so clearing first would just be undone.
            if being_disabled:
                await home.coordinator.clear_cache()
            elif _is_storage_obsolete(entry, home):
                await _async_remove_storage(hass, entry.entry_id, home.subentry_id)
                log.debug("Dropped cached data of subentry %s", home.subentry_id)

    return unload_ok


async def async_remove_entry(
    hass: HomeAssistant,
    entry: ElectricityPricesConfigEntry,
) -> None:
    """Handle removal of an entry."""
    # Also what a home left behind that was removed while the entry was not loaded
    stored = await hass.async_add_executor_job(_stored_subentry_ids, hass, entry.entry_id)
    for subentry_id in stored | entry.subentries.keys():
        await _async_remove_storage(hass, entry.entry_id, subentry_id)
    ir.async_delete_issue(hass, DOMAIN, rejected_issue_id(entry.entry_id))
    LOGGER.debug("[electricity_prices] async_remove_entry removed the storage of entry_id=%s", entry.entry_id)

    if not any(other.entry_id != entry.entry_id for other in hass.config_entries.async_entries(DOMAIN)):
        await async_forget_blueprints(hass)
        await async_forget_automation_memory(hass)
        await async_forget_appliance_runs(hass)
        await async_forget_forecasts(hass)
