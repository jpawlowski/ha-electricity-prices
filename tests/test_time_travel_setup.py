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

from custom_components.electricity_prices import _async_create_home_data, _async_handle_subentry_change
from custom_components.electricity_prices.const import (
    CONF_HEADLESS,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    CONF_VIRTUAL_TIME_OFFSET_HOURS,
    CONF_VIRTUAL_TIME_OFFSET_MINUTES,
)
from custom_components.electricity_prices.data import ElectricityPricesData, ElectricityPricesHomeData
from custom_components.electricity_prices.time_travel import SUBENTRY_TYPE_TIME_TRAVEL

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
        CONF_VIRTUAL_TIME_OFFSET_DAYS: days,
        CONF_VIRTUAL_TIME_OFFSET_HOURS: 0,
        CONF_VIRTUAL_TIME_OFFSET_MINUTES: 0,
        CONF_HEADLESS: headless,
    }
    return subentry


def _make_entry(subentries: dict[str, Mock]) -> Mock:
    """Build a config entry mock holding the given subentries."""
    entry = Mock()
    entry.entry_id = "entry123"
    entry.title = "My House"
    entry.data = {"provider": "tibber"}
    entry.subentries = subentries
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
        )
        yield pool_factory, coordinator_cls


@pytest.mark.unit
async def test_a_home_and_each_view_get_their_own_coordinator_and_pool(stub_setup: tuple[Mock, Mock]) -> None:
    """Sharing a pool would make the live clock and the views fight over the GC-protected range."""
    pool_factory, coordinator_cls = stub_setup
    pool_factory.side_effect = [Mock(name="pool_home"), Mock(name="pool_view")]
    view = _make_subentry("01JAAA", -7)
    entry = _make_entry({"01JAAA": view})

    home_data = await _async_create_home_data(Mock(), entry, Mock())
    view_data = await _async_create_home_data(Mock(), entry, Mock(), view)

    assert home_data.interval_pool is not view_data.interval_pool
    assert [call.kwargs["view"] for call in coordinator_cls.call_args_list] == [None, view]
    assert (home_data.subentry_id, home_data.config) == (None, {})
    assert (view_data.subentry_id, view_data.config) == ("01JAAA", view.data)
    assert view_data.config is not view.data


def _running(view: Mock | None = None, **coordinator: object) -> ElectricityPricesHomeData:
    """Return what runs for a home or a view, with a coordinator that can be shut down."""
    return ElectricityPricesHomeData(
        coordinator=Mock(async_shutdown=AsyncMock(), clear_cache=AsyncMock(), view=view, **coordinator),
        interval_pool=Mock(async_shutdown=AsyncMock()),
        subentry_id=view.subentry_id if view else None,
    )


def _runtime(homes: dict[str, ElectricityPricesHomeData], *views: ElectricityPricesHomeData) -> ElectricityPricesData:
    """Return the runtime data of an entry with these homes and views."""
    return ElectricityPricesData(
        provider=Mock(), integration=Mock(), homes=homes, views={str(view.subentry_id): view for view in views}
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
    entry.runtime_data = Mock(
        views={
            subentry_id: ElectricityPricesHomeData(
                coordinator=Mock(view=subentry),
                interval_pool=Mock(),
                config=dict(subentry.data),
            )
            for subentry_id, subentry in subentries.items()
        }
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


@pytest.mark.unit
async def test_changed_offset_reloads_and_drops_the_cache() -> None:
    """
    Test moving a view's offset reloads it and throws its cached window away.

    Scenario: Same subentry ID, different day offset than what was set up.
    Expected: Reload plus a storage purge - the view now points at a different
        stretch of history, so the old window is dead weight.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    # In place, as async_update_subentry() does - not a replacement object.
    entry.subentries["01JAAA"].data[CONF_VIRTUAL_TIME_OFFSET_DAYS] = -21
    hass = Mock()

    store = Mock(async_remove=AsyncMock())
    with (
        patch(f"{MODULE}.Store", return_value=store),
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
    ):
        await _async_handle_subentry_change(hass, entry)

    store.async_remove.assert_awaited_once()
    remove_pool.assert_awaited_once_with(hass, "entry123_01JAAA")
    hass.config_entries.async_schedule_reload.assert_called_once_with("entry123")


@pytest.mark.unit
async def test_presentation_change_keeps_the_cache() -> None:
    """
    Test toggling headless reloads without discarding data.

    Scenario: Same offset, headless flipped on.
    Expected: A reload (the entity set changes) but no purge - the view still
        needs exactly the same intervals, and refetching them would be waste.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    # In place, as async_update_subentry() does - not a replacement object.
    entry.subentries["01JAAA"].data[CONF_HEADLESS] = True
    hass = Mock()

    store = Mock(async_remove=AsyncMock())
    with (
        patch(f"{MODULE}.Store", return_value=store),
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
    ):
        await _async_handle_subentry_change(hass, entry)

    store.async_remove.assert_not_awaited()
    remove_pool.assert_not_awaited()
    hass.config_entries.async_schedule_reload.assert_called_once_with("entry123")


@pytest.mark.unit
async def test_removed_view_purges_its_storage() -> None:
    """
    Test deleting a view removes its cache and interval pool storage.

    Scenario: A configured view disappears from the entry.
    Expected: Its store is removed and the entry reloads - otherwise the
        storage would linger until the whole config entry is deleted.
    """
    entry = _entry_with_runtime({"01JAAA": _make_subentry("01JAAA", -7)})
    entry.subentries = {}
    hass = Mock()

    store = Mock(async_remove=AsyncMock())
    with (
        patch(f"{MODULE}.Store", return_value=store) as store_cls,
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
    ):
        await _async_handle_subentry_change(hass, entry)

    assert store_cls.call_args.args[2] == "electricity_prices.entry123.01JAAA"
    store.async_remove.assert_awaited_once()
    remove_pool.assert_awaited_once_with(hass, "entry123_01JAAA")
    hass.config_entries.async_schedule_reload.assert_called_once_with("entry123")


@pytest.mark.unit
@patch(
    "custom_components.electricity_prices.entity_utils.device.dr.async_get_device_id_by_identifier",
    return_value="home-device-id",
)
async def test_headless_view_gets_diagnostic_sensors_only(home_device_lookup: Mock) -> None:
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
    entry.options = {}
    entry.runtime_data = _runtime(
        {"entry123": _running(headless=False, config_entry=entry)},
        _running(_make_subentry("01JNORMAL", -7), headless=False, config_entry=entry),
        _running(_make_subentry("01JHEADLESS", -7), headless=True, config_entry=entry),
    )

    added: dict[str | None, list] = {}

    def _add(entities, **kwargs) -> None:
        added.setdefault(kwargs.get("config_subentry_id"), []).extend(entities)

    await async_setup_entry(Mock(), entry, _add)

    headless = added["01JHEADLESS"]
    normal = added["01JNORMAL"]

    assert headless, "a headless view must still expose its diagnostic sensors"
    assert len(headless) < len(normal)
    assert all(e.entity_description.entity_category == EntityCategory.DIAGNOSTIC for e in headless)


@pytest.mark.unit
async def test_headless_view_gets_no_binary_sensors() -> None:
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
        {"entry123": _running(headless=False, config_entry=entry)},
        _running(_make_subentry("01JHEADLESS", -7), headless=True, config_entry=entry),
    )

    added: dict[str | None, list] = {}

    def _add(entities, **kwargs) -> None:
        added.setdefault(kwargs.get("config_subentry_id"), []).extend(entities)

    await async_setup_entry(Mock(), entry, _add)

    assert "01JHEADLESS" not in added
    assert added[None], "the live entry still gets its binary sensors"


@pytest.mark.unit
async def test_disabling_the_entry_drops_caches() -> None:
    """
    Test disabling an entry throws its cached data away.

    Scenario: Home Assistant unloads the entry with disabled_by set.
    Expected: Pool storage removed and every coordinator's cache cleared. A
        disabled entry may stay off for weeks; whatever is cached now would be
        stale on the way back in.
    """
    from custom_components.electricity_prices import async_unload_entry  # noqa: PLC0415

    entry = _make_entry({})
    entry.disabled_by = "user"
    home, view = _running(), _running(_make_subentry("01JAAA", -7))
    entry.runtime_data = _runtime({"entry123": home}, view)

    hass = Mock()
    hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
    hass.config_entries.async_entries = Mock(return_value=[entry])

    with (
        patch(f"{MODULE}.async_remove_pool_storage", new_callable=AsyncMock) as remove_pool,
        patch(f"{MODULE}.async_save_pool_state", new_callable=AsyncMock) as save_pool,
    ):
        assert await async_unload_entry(hass, entry) is True

    assert save_pool.await_count == 0
    assert {call.args[1] for call in remove_pool.await_args_list} == {"entry123", "entry123_01JAAA"}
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
    from custom_components.electricity_prices import async_unload_entry  # noqa: PLC0415

    entry = _make_entry({})
    entry.disabled_by = None
    home = _running()
    entry.runtime_data = _runtime({"entry123": home})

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
async def test_every_home_gets_its_entities_under_its_own_subentry(home_device_lookup: Mock, platform: str) -> None:
    """The platforms serve all homes of an entry; each one's entities are filed under its subentry."""
    setup = importlib.import_module(f"custom_components.electricity_prices.{platform}").async_setup_entry
    entry = _make_entry({})
    entry.options = {}
    homes = {name: _running(headless=False, config_entry=entry) for name in ("01JHOMEA", "01JHOMEB")}
    for name, home in homes.items():
        home.subentry_id = name
    entry.runtime_data = _runtime(homes)
    added: dict[str | None, list] = {}

    await setup(
        Mock(), entry, lambda entities, **kwargs: added.setdefault(kwargs["config_subentry_id"], []).extend(entities)
    )

    assert set(added) == {"01JHOMEA", "01JHOMEB"}
    for name, entities in added.items():
        assert entities
        assert {entity.coordinator for entity in entities} == {homes[name].coordinator}
