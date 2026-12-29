"""
Unit tests for the time-travel setup wiring in __init__.py.

Covers the control flow that decides how many coordinators exist and when the
config entry has to be reloaded - the parts that a pure data-level test would
miss.
"""

import importlib
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.electricity_prices import (
    _async_create_home_data,
    _async_handle_subentry_change,
    _home_setup_config,
    _view_setup_config,
    async_unload_entry,
)
from custom_components.electricity_prices.const import (
    CONF_HEADLESS,
    CONF_HOME_ID,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    CONF_VIRTUAL_TIME_OFFSET_HOURS,
    CONF_VIRTUAL_TIME_OFFSET_MINUTES,
)
from custom_components.electricity_prices.data import ElectricityPricesData, ElectricityPricesHomeData
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL
from custom_components.electricity_prices.utils.home_config import ElectricityPricesHomeConfig
from homeassistant.core import HomeAssistant
from tests.conftest import TEST_HOME_ID, home_subentry, make_home_config

if TYPE_CHECKING:
    from collections.abc import Iterator

MODULE = "custom_components.electricity_prices"


def _make_subentry(
    subentry_id: str,
    days: int,
    subentry_type: str = SUBENTRY_TYPE_TIME_TRAVEL,
    *,
    headless: bool = False,
) -> Mock:
    """Build a config subentry mock."""
    subentry = Mock()
    subentry.subentry_id = subentry_id
    subentry.subentry_type = subentry_type
    subentry.title = f"View {subentry_id}"
    subentry.data = {
        CONF_HOME_ID: TEST_HOME_ID,
        CONF_VIRTUAL_TIME_OFFSET_DAYS: days,
        CONF_VIRTUAL_TIME_OFFSET_HOURS: 0,
        CONF_VIRTUAL_TIME_OFFSET_MINUTES: 0,
        CONF_HEADLESS: headless,
    }
    return subentry


def _make_entry(subentries: dict[str, Mock]) -> Mock:
    """Build a config entry mock with a home and the given subentries."""
    entry = Mock()
    entry.entry_id = "entry123"
    entry.title = "My House"
    entry.data = {"provider": "tibber"}
    home = home_subentry(subentry_id="01JHOME", title="My House")
    entry.subentries = {"01JHOME": Mock(**home), **subentries}
    entry.runtime_data = None
    return entry


@pytest.fixture
def stub_setup() -> Iterator[tuple[Mock, Mock]]:
    """Patch away pool creation and the coordinator so only the wiring is tested."""
    with (
        patch(f"{MODULE}._async_create_interval_pool", new_callable=AsyncMock) as pool_factory,
        patch(f"{MODULE}.ElectricityPricesDataUpdateCoordinator") as coordinator_cls,
    ):
        coordinator_cls.side_effect = lambda **kwargs: Mock(
            load_cache=AsyncMock(),
            time_offset="offset",
            view=kwargs.get("view"),
            subentry_id=(kwargs.get("view") or kwargs["home_config"]).subentry_id,
        )
        yield pool_factory, coordinator_cls


@pytest.mark.unit
async def test_a_home_and_each_view_get_their_own_coordinator_and_pool(stub_setup: tuple[Mock, Mock]) -> None:
    """Sharing a pool would make the live clock and the views fight over the GC-protected range."""
    pool_factory, coordinator_cls = stub_setup
    pool_factory.side_effect = [Mock(name="pool_home"), Mock(name="pool_view")]
    view = _make_subentry("01JAAA", -7)
    home_config = make_home_config()
    entry = _make_entry({home_config.subentry_id: Mock(subentry_type="home", title="My House"), "01JAAA": view})

    home_data = await _async_create_home_data(Mock(), entry, home_config, Mock())
    view_data = await _async_create_home_data(Mock(), entry, home_config, Mock(), view)

    assert home_data.interval_pool is not view_data.interval_pool
    assert [call.kwargs["view"] for call in coordinator_cls.call_args_list] == [None, view]
    assert (home_data.subentry_id, home_data.config) == (
        home_config.subentry_id,
        {"title": home_config.title, "has_feed_in": False, "forecast_server": None, "wind_sun": False},
    )
    assert (view_data.subentry_id, view_data.config) == ("01JAAA", {"title": view.title, **view.data})
    assert view_data.config is not view.data


def _running(view: Mock | None = None, **coordinator: object) -> ElectricityPricesHomeData:
    """Return what runs for a home or a view, with a coordinator that can be shut down."""
    return ElectricityPricesHomeData(
        coordinator=Mock(
            async_shutdown=AsyncMock(),
            clear_cache=AsyncMock(),
            view=view,
            home_config=make_home_config(options={}),
            **coordinator,
        ),
        interval_pool=Mock(async_shutdown=AsyncMock()),
        subentry_id=view.subentry_id if view else "01JHOME",
    )


def _runtime(homes: dict[str, ElectricityPricesHomeData], *views: ElectricityPricesHomeData) -> ElectricityPricesData:
    """Return the runtime data of an entry with these homes and views."""
    return ElectricityPricesData(
        provider=Mock(),
        price_source=Mock(),
        integration=Mock(),
        homes=homes,
        views={str(view.subentry_id): view for view in views},
    )


def _entry_with_runtime(subentries: dict[str, Mock]) -> Mock:
    """
    Build an entry whose runtime data matches its current subentries.

    The runtime snapshot is a copy, mirroring production: Home Assistant mutates
    ConfigSubentry in place on reconfigure, so a test that hands out fresh mock
    objects instead would not notice a listener comparing against a live
    reference - which is exactly how that bug slipped through once.
    """
    entry = _make_entry(subentries)
    home = _running()
    home.config = _home_setup_config(ElectricityPricesHomeConfig(entry, entry.subentries["01JHOME"]))
    entry.runtime_data = _runtime(
        {"01JHOME": home},
        *(
            ElectricityPricesHomeData(
                coordinator=Mock(view=subentry, async_shutdown=AsyncMock()),
                interval_pool=Mock(async_shutdown=AsyncMock()),
                subentry_id=subentry_id,
                config=_view_setup_config(subentry),
            )
            for subentry_id, subentry in subentries.items()
        ),
    )
    return entry


@pytest.mark.unit
async def test_options_update_does_not_reload() -> None:
    """
    Test a plain options change does not trigger a reload.

    Scenario: The update listener fires but the subentry configuration is
        unchanged (an options update).
    Expected: No reload - the coordinator handles options in place, reloading
        would drop and rebuild every entity for nothing.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    hass = Mock()

    await _async_handle_subentry_change(hass, entry)

    hass.config_entries.async_schedule_reload.assert_not_called()


@pytest.mark.unit
async def test_added_view_triggers_reload() -> None:
    """
    Test adding a view reloads the entry.

    Scenario: A subentry exists that has no runtime coordinator yet.
    Expected: Reload, because coordinators and entities are wired up in setup.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    entry.subentries = dict(entry.subentries) | {"01JBBB": _make_subentry("01JBBB", -14)}
    hass = Mock()

    await _async_handle_subentry_change(hass, entry)

    hass.config_entries.async_schedule_reload.assert_called_once_with("entry123")


async def _change_and_unload(entry: Mock) -> tuple[AsyncMock, AsyncMock, AsyncMock]:
    """Let the listener see the changed entry, then unload it as the reload does; return what touched the storage."""
    hass = Mock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    entry.disabled_by = None
    store = Mock(async_remove=AsyncMock())
    with (
        patch(f"{MODULE}.Store", return_value=store),
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
        patch(f"{MODULE}.async_save_pool_state", new_callable=AsyncMock) as save_pool,
    ):
        await _async_handle_subentry_change(hass, entry)
        hass.config_entries.async_schedule_reload.assert_called_once_with("entry123")
        assert await async_unload_entry(hass, entry)
    return store.async_remove, remove_pool, save_pool


@pytest.mark.unit
@pytest.mark.parametrize("change", ["offset", "removed"])
async def test_a_moved_or_removed_view_drops_its_storage(change: str) -> None:
    """
    Nothing reads the old window again, so the reload must not save it once more.

    Shutting a coordinator down writes its cache, which is why the storage goes only afterwards.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    if change == "offset":
        # In place, as async_update_subentry() does - not a replacement object.
        entry.subentries["01JAAA"].data[CONF_VIRTUAL_TIME_OFFSET_DAYS] = -21
    else:
        del entry.subentries["01JAAA"]

    remove_store, remove_pool, save_pool = await _change_and_unload(entry)

    remove_store.assert_awaited_once()
    remove_pool.assert_awaited_once()
    assert remove_pool.await_args is not None
    assert remove_pool.await_args.args[1] == "entry123_01JAAA"
    assert [call.args[1] for call in save_pool.await_args_list] == ["entry123_01JHOME"]


@pytest.mark.unit
@pytest.mark.parametrize("change", ["headless", "renamed"])
async def test_a_presentation_change_reloads_and_keeps_the_storage(change: str) -> None:
    """The view still needs exactly the same intervals, and refetching them would be waste."""
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    if change == "headless":
        entry.subentries["01JAAA"].data[CONF_HEADLESS] = True
    else:
        entry.subentries["01JAAA"].title = "Last week"

    remove_store, remove_pool, save_pool = await _change_and_unload(entry)

    remove_store.assert_not_awaited()
    remove_pool.assert_not_awaited()
    assert [call.args[1] for call in save_pool.await_args_list] == ["entry123_01JHOME", "entry123_01JAAA"]


@pytest.mark.unit
@patch(
    "custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier",
    return_value="home-device-id",
)
@patch("custom_components.electricity_prices.entity.base.price_varies", return_value=None)
async def test_headless_view_gets_diagnostic_sensors_only(
    price_varies: Mock, home_device_lookup: Mock, hass: HomeAssistant
) -> None:
    """
    Test a headless view creates no price entities.

    Scenario: One normal and one headless view, both set up on the sensor
        platform.
    Expected: The headless view only receives diagnostic sensors. Its data is
        still fetched - the point is to avoid dozens of price entities per
        comparison view, not to stop collecting.
    """
    from custom_components.electricity_prices.sensor import async_setup_entry  # noqa: PLC0415
    from homeassistant.const import EntityCategory  # noqa: PLC0415

    entry = Mock()
    entry.data = {"provider": "tibber"}
    entry.runtime_data = _runtime(
        {"01JHOME": _running(headless=False, config_entry=entry)},
        _running(_make_subentry("01JNORMAL", -7), headless=False, config_entry=entry),
        _running(_make_subentry("01JHEADLESS", -7), headless=True, config_entry=entry),
    )

    added: dict[str | None, list] = {}

    def _add(entities, **kwargs) -> None:
        added.setdefault(kwargs.get("config_subentry_id"), []).extend(entities)

    await async_setup_entry(hass, entry, _add)

    headless = added["01JHEADLESS"]
    normal = added["01JNORMAL"]

    assert headless, "a headless view must still expose its diagnostic sensors"
    assert len(headless) < len(normal)
    assert all(e.entity_description.entity_category == EntityCategory.DIAGNOSTIC for e in headless)


@pytest.mark.unit
async def test_headless_view_gets_no_binary_sensors(hass: HomeAssistant) -> None:
    """
    Test headless views are skipped entirely on the non-sensor platforms.

    Scenario: A headless view set up on the binary sensor platform.
    Expected: Nothing is added for it - binary sensors carry no diagnostics that
        would justify the clutter.
    """
    from custom_components.electricity_prices.binary_sensor import async_setup_entry  # noqa: PLC0415

    entry = Mock()
    entry.data = {"provider": "tibber"}
    entry.runtime_data = _runtime(
        {"01JHOME": _running(headless=False, config_entry=entry)},
        _running(_make_subentry("01JHEADLESS", -7), headless=True, config_entry=entry),
    )

    added: dict[str | None, list] = {}

    def _add(entities, **kwargs) -> None:
        added.setdefault(kwargs.get("config_subentry_id"), []).extend(entities)

    await async_setup_entry(hass, entry, _add)

    assert "01JHEADLESS" not in added
    assert added["01JHOME"], "the home still gets its binary sensors"


@pytest.mark.unit
async def test_disabling_the_entry_drops_caches() -> None:
    """
    Test disabling an entry throws its cached data away.

    Scenario: Home Assistant unloads the entry with disabled_by set.
    Expected: Pool storage removed and every coordinator's cache cleared. A
        disabled entry may stay off for weeks; whatever is cached now would be
        stale on the way back in.
    """
    entry = _make_entry({})
    entry.disabled_by = "user"
    home, view = _running(), _running(_make_subentry("01JAAA", -7))
    entry.runtime_data = _runtime({"01JHOME": home}, view)

    hass = Mock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    hass.config_entries.async_entries = Mock(return_value=[entry])

    with (
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
        patch(f"{MODULE}.async_save_pool_state", new_callable=AsyncMock) as save_pool,
    ):
        assert await async_unload_entry(hass, entry) is True

    assert save_pool.await_count == 0
    assert {call.args[1] for call in remove_pool.await_args_list} == {"entry123_01JHOME", "entry123_01JAAA"}
    home.coordinator.clear_cache.assert_awaited_once()
    view.coordinator.clear_cache.assert_awaited_once()


@pytest.mark.unit
async def test_reload_keeps_caches() -> None:
    """
    Test a plain reload preserves the cached data.

    Scenario: The entry is unloaded without being disabled (reload, restart).
    Expected: Pool state saved, nothing cleared - surviving restarts is the
        whole point of the persistent store.
    """
    entry = _make_entry({})
    entry.disabled_by = None
    home = _running()
    entry.runtime_data = _runtime({"01JHOME": home})

    hass = Mock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    hass.config_entries.async_entries = Mock(return_value=[entry])

    with (
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
        patch(f"{MODULE}.async_save_pool_state", new_callable=AsyncMock) as save_pool,
    ):
        assert await async_unload_entry(hass, entry) is True

    save_pool.assert_awaited_once()
    remove_pool.assert_not_awaited()
    home.coordinator.clear_cache.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.parametrize("platform", ["sensor", "binary_sensor", "number", "switch"])
@patch("custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier")
async def test_every_home_gets_its_entities_under_its_own_subentry(
    home_device_lookup: Mock, hass: HomeAssistant, platform: str
) -> None:
    """The platforms serve all homes of an entry; each one's entities are filed under its subentry."""
    setup = importlib.import_module(f"custom_components.electricity_prices.{platform}").async_setup_entry
    entry = _make_entry({})
    homes = {name: _running(headless=False, config_entry=entry) for name in ("01JHOMEA", "01JHOMEB")}
    for name, home in homes.items():
        home.subentry_id = name
    entry.runtime_data = _runtime(homes)
    added: dict[str | None, list] = {}

    await setup(
        hass, entry, lambda entities, **kwargs: added.setdefault(kwargs["config_subentry_id"], []).extend(entities)
    )

    assert set(added) == {"01JHOMEA", "01JHOMEB"}
    for name, entities in added.items():
        assert entities
        assert {entity.coordinator for entity in entities} == {homes[name].coordinator}
