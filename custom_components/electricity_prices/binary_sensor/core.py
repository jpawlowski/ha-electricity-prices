"""Binary sensor core class for electricity_prices."""

from functools import partial
from typing import TYPE_CHECKING

from custom_components.electricity_prices.coordinator import TIME_SENSITIVE_ENTITY_KEYS
from custom_components.electricity_prices.coordinator.core import get_connection_state
from custom_components.electricity_prices.coordinator.helpers import get_tomorrow_status
from custom_components.electricity_prices.entity import ElectricityPricesEntity
from custom_components.electricity_prices.entity_utils import get_binary_sensor_icon
from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.restore_state import RestoreEntity

from .attributes import (
    build_sync_extra_state_attributes,
    get_current_phase_type,
    get_phase_attributes,
    get_price_intervals_attributes,
    get_tomorrow_data_available_attributes,
)
from .feed_in_attributes import get_feed_in_period_attributes

if TYPE_CHECKING:
    from collections.abc import Callable

    from custom_components.electricity_prices.coordinator import ElectricityPricesDataUpdateCoordinator
    from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService

    from .definitions import ElectricityPricesBinarySensorDescription


# Sentinel for _last_written_state: forces first write after init or coordinator update
_SENTINEL = object()


class ElectricityPricesBinarySensor(ElectricityPricesEntity, BinarySensorEntity, RestoreEntity):
    """electricity_prices binary_sensor class with state restoration."""

    entity_description: ElectricityPricesBinarySensorDescription

    def __init__(
        self,
        coordinator: ElectricityPricesDataUpdateCoordinator,
        entity_description: ElectricityPricesBinarySensorDescription,
    ) -> None:
        """Initialize the binary_sensor class."""
        super().__init__(coordinator, entity_description)
        self._state_getter: Callable | None = self._get_value_getter()
        self._time_sensitive_remove_listener: Callable | None = None
        # State change detection for call-avoidance optimization (see sensor/core.py for rationale)
        self._last_written_state: bool | object | None = _SENTINEL

    async def async_added_to_hass(self) -> None:
        """When entity is added to hass."""
        await super().async_added_to_hass()

        # What the recorder leaves out follows the binary sensor's attribute declaration
        self._apply_recorder_exclusions()

        # Restore last state if available
        if (last_state := await self.async_get_last_state()) is not None and last_state.state in ("on", "off"):
            # Restore binary state (on/off) - will be used until first coordinator update
            self._attr_is_on = last_state.state == "on"

        # Register with coordinator for time-sensitive updates if applicable
        if self.entity_description.key in TIME_SENSITIVE_ENTITY_KEYS:
            self._time_sensitive_remove_listener = self.coordinator.async_add_time_sensitive_listener(
                self._handle_time_sensitive_update
            )

    @callback
    def async_entity_id_changed(self, old_entity_id: str) -> None:
        """Accept an in-place rename."""

    async def async_will_remove_from_hass(self) -> None:
        """When entity will be removed from hass."""
        await super().async_will_remove_from_hass()

        # Remove time-sensitive listener if registered
        if self._time_sensitive_remove_listener:
            self._time_sensitive_remove_listener()
            self._time_sensitive_remove_listener = None

    @callback
    def _handle_time_sensitive_update(self, time_service: ElectricityPricesTimeService) -> None:
        """
        Handle time-sensitive update from coordinator.

        Args:
            time_service: ElectricityPricesTimeService instance with reference time for this update cycle

        """
        # Store TimeService from Timer #2 for calculations during this update cycle
        self.coordinator.time = time_service

        # Call-avoidance: period binary sensors only change at period boundaries,
        # not every 15 minutes. Skip expensive async_write_ha_state() when unchanged.
        current_state = self.is_on
        if current_state != self._last_written_state:
            self._last_written_state = current_state
            self.async_write_ha_state()

    def _get_value_getter(self) -> Callable | None:
        """Return the appropriate value getter method based on the sensor type."""
        key = self.entity_description.key

        state_getters = {
            "peak_price_period": self._peak_price_state,
            "best_price_period": self._best_price_state,
            "best_feed_in_period": self._best_feed_in_state,
            "in_rising_price_phase": lambda: self._in_phase_state("rising"),
            "in_falling_price_phase": lambda: self._in_phase_state("falling"),
            "in_flat_price_phase": lambda: self._in_phase_state("flat"),
            "feed_in_costs_money": partial(self._is_below_zero, "feed_in"),
            "consumption_earns_money": partial(self._is_below_zero, "total"),
            "connection": lambda: get_connection_state(self.coordinator),
            "tomorrow_data_available": self._tomorrow_data_available_state,
            "has_ventilation_system": partial(self._home_detail_state, "has_ventilation_system"),
            "realtime_consumption_enabled": partial(self._home_detail_state, "realtime_consumption_enabled"),
        }

        return state_getters.get(key)

    def _best_price_state(self) -> bool | None:
        """Return True if the current time is within a best price period."""
        if not self.coordinator.data:
            return None
        attrs = get_price_intervals_attributes(
            self.coordinator.data,
            reverse_sort=False,
            time=self.coordinator.time,
            home_config=self.coordinator.home_config,
            include_forecast=False,
        )
        if not attrs:
            return False  # Should not happen, but safety fallback
        start = attrs.get("start")
        end = attrs.get("end")
        if not start or not end:
            return False  # No period found = sensor is off
        time = self.coordinator.time
        return time.is_time_in_period(start, end)

    def _best_feed_in_state(self) -> bool | None:
        """Return True if now is one of the best times to feed in."""
        if not self.coordinator.data:
            return None
        attrs = self._get_sensor_attributes() or {}
        start = attrs.get("start")
        end = attrs.get("end")
        if not start or not end:
            return False
        return self.coordinator.time.is_current_interval(start, end)

    def _peak_price_state(self) -> bool | None:
        """Return True if the current time is within a peak price period."""
        if not self.coordinator.data:
            return None
        attrs = get_price_intervals_attributes(
            self.coordinator.data,
            reverse_sort=True,
            time=self.coordinator.time,
            home_config=self.coordinator.home_config,
            include_forecast=False,
        )
        if not attrs:
            return False  # Should not happen, but safety fallback
        start = attrs.get("start")
        end = attrs.get("end")
        if not start or not end:
            return False  # No period found = sensor is off
        time = self.coordinator.time
        return time.is_time_in_period(start, end)

    def _in_phase_state(self, phase_type: str) -> bool | None:
        """Return True if the current intra-day price phase matches phase_type."""
        if not self.coordinator.data:
            return None
        current_type = get_current_phase_type(self.coordinator.data, time=self.coordinator.time)
        if current_type is None:
            return None
        return current_type == phase_type

    def _is_below_zero(self, field: str) -> bool | None:
        """Return whether a price of the current interval is negative, or None without one."""
        price = (self.coordinator.get_current_interval() or {}).get(field)
        return None if price is None else price < 0

    def _tomorrow_data_available_state(self) -> bool | None:
        """Return True if tomorrow's data is fully available, False if not, None if unknown."""
        # Auth errors: Cannot reliably check - return unknown
        # User must fix auth via reauth flow before we can determine tomorrow data availability
        if isinstance(self.coordinator.last_exception, ConfigEntryAuthFailed):
            return None

        # No data: unknown state (initializing or error)
        if not self.coordinator.data:
            return None

        return get_tomorrow_status(self.coordinator.data, time=self.coordinator.time) == "full"

    @property
    def available(self) -> bool:
        """
        Return if entity is available.

        Override base implementation for connection sensor which should
        always be available to show connection state.
        """
        # Connection sensor is always available (shows connection state)
        if self.entity_description.key == "connection":
            return True

        # All other binary sensors use base availability logic
        return super().available

    @property
    def force_update(self) -> bool:
        """
        Force update for connection sensor to record all state changes.

        Connection sensor should write every state change to history,
        even if the state (on/off) is the same, to track connectivity issues.
        """
        return self.entity_description.key == "connection"

    def _home_detail_state(self, key: str) -> bool | None:
        """Return a yes/no detail of the home, or None if the price source does not know it."""
        home = self.coordinator.home
        value = home.details.get(key) if home and self.coordinator.data else None
        return value if isinstance(value, bool) else None

    def _get_tomorrow_data_available_attributes(self) -> dict | None:
        """Return attributes for tomorrow_data_available binary sensor."""
        return get_tomorrow_data_available_attributes(self.coordinator.data, time=self.coordinator.time)

    def _get_sensor_attributes(self) -> dict | None:
        """
        Get sensor-specific attributes.

        Returns a dictionary of sensor-specific attributes, or None if no
        attributes are needed.
        """
        key = self.entity_description.key

        if key == "peak_price_period":
            return get_price_intervals_attributes(
                self.coordinator.data,
                reverse_sort=True,
                time=self.coordinator.time,
                home_config=self.coordinator.home_config,
            )
        if key == "best_price_period":
            return get_price_intervals_attributes(
                self.coordinator.data,
                reverse_sort=False,
                time=self.coordinator.time,
                home_config=self.coordinator.home_config,
            )
        if key == "best_feed_in_period":
            return get_feed_in_period_attributes(
                self.coordinator.data, time=self.coordinator.time, home_config=self.coordinator.home_config
            )
        if key == "tomorrow_data_available":
            return self._get_tomorrow_data_available_attributes()

        if key == "connection":
            return self._get_connection_attributes()

        if key in ("in_rising_price_phase", "in_falling_price_phase", "in_flat_price_phase"):
            return get_phase_attributes(self.coordinator.data, time=self.coordinator.time)

        return None

    def _get_connection_attributes(self) -> dict | None:
        """
        Build attributes for the connection sensor.

        Distinguishes a healthy connection from degraded cache-fallback operation,
        so users can tell when the integration is running on locally cached data
        during a temporary outage of the price source.
        """
        last_update = self.coordinator.last_successful_update
        return {
            "using_cached_data": self.coordinator.using_cached_fallback,
            "last_successful_update": last_update.isoformat() if last_update else None,
            # pending: contract not started, no prices yet; ended: entities stay on its last day
            "subscription_phase": self.coordinator.subscription_phase,
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Handle updated data from the coordinator."""
        # Coordinator updates bring new API data — always write to ensure fresh state.
        # Reset _last_written_state so timer-based handlers also write next cycle.
        self._last_written_state = _SENTINEL
        self.async_write_ha_state()

    @property
    def is_on(self) -> bool | None:
        """Return true if the binary_sensor is on."""
        try:
            if not self.coordinator.data or not self._state_getter:
                return None

            return self._state_getter()

        except (KeyError, ValueError, TypeError) as ex:
            self.coordinator.logger.exception(
                "Error getting binary sensor state",
                extra={
                    "error": str(ex),
                    "entity": self.entity_description.key,
                },
            )
            return None

    @property
    def icon(self) -> str | None:
        """Return the icon based on binary sensor state."""
        key = self.entity_description.key

        # Use shared icon utility
        icon = get_binary_sensor_icon(
            key,
            is_on=self.is_on,
            has_future_periods_callback=self._has_future_periods,
        )

        # Fall back to the description's fallback icon
        return icon or self.entity_description.fallback_icon

    def _has_future_periods(self) -> bool:
        """
        Check if there are any future periods.

        Returns True if any period starts in the future (no time limit).
        This ensures icons show "waiting" state whenever periods are scheduled.
        """
        attrs = self._get_sensor_attributes()
        if not attrs or "periods" not in attrs:
            return False

        time = self.coordinator.time
        periods = attrs.get("periods", [])

        # Check if any period starts in the future (no time limit)
        for period in periods:
            start_str = period.get("start")
            if start_str:
                # Already datetime object (periods come from coordinator.data)
                start_time = start_str if not isinstance(start_str, str) else time.parse_datetime(start_str)

                # Period starts in the future
                if start_time and time.is_in_future(start_time):
                    return True

        return False

    @property
    def extra_state_attributes(self) -> dict | None:
        """Return additional state attributes synchronously."""
        try:
            # Get the sensor-specific attributes
            if not self.coordinator.data:
                return None

            sensor_attrs = self._get_sensor_attributes()

            # Use extracted function to build all attributes
            attributes = build_sync_extra_state_attributes(
                self.entity_description.key,
                self.entity_description.translation_key,
                self.hass,
                home_config=self.coordinator.home_config,
                sensor_attrs=sensor_attrs,
                is_on=self.is_on,
                time=self.coordinator.time,
            )

        except (KeyError, ValueError, TypeError) as ex:
            self.coordinator.logger.exception(
                "Error getting binary sensor attributes",
                extra={
                    "error": str(ex),
                    "entity": self.entity_description.key,
                },
            )
            return None

        if attributes:
            self._screen_attributes(attributes)
        return attributes

    async def async_update(self) -> None:
        """Force a refresh when homeassistant.update_entity is called."""
        # Always refresh coordinator data
        await self.coordinator.async_request_refresh()
