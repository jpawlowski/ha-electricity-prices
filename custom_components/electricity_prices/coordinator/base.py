"""Data update coordinator for electricity_prices."""

from datetime import datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)
from custom_components.electricity_prices.const import CONF_CHANNEL_ID, CONF_TIMEZONE, DOMAIN, LOGGER
from custom_components.electricity_prices.logic.clock import (
    ElectricityPricesMoment,
    ElectricityPricesTimeShift,
    midnight,
)
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed, UpdateFailedUnreachable
from homeassistant.util import dt as dt_util

from .channel_data import ElectricityPricesChannelData

if TYPE_CHECKING:
    from custom_components.electricity_prices.api import ElectricityPricesProvider
    from custom_components.electricity_prices.data import ElectricityPricesConfigEntry
    from homeassistant.config_entries import ConfigSubentry
    from homeassistant.core import HomeAssistant

    from .price_store import ElectricityPricesPriceStore

UPDATE_INTERVAL = timedelta(minutes=15)
MIN_RETRY_AFTER = 10.0
MAX_RETRY_AFTER = timedelta(hours=1).total_seconds()

# Statistics over the 24 hours before yesterday's intervals reach back this far.
HISTORY_DAYS = 2

# The day-ahead auction of the coupled European markets publishes tomorrow's prices from about 13:00 on this clock.
MARKET_TIMEZONE = "Europe/Berlin"
PUBLICATION_TIME = time(13)

# A contract that has not started has no prices for days or weeks.
EMPTY_RETRY_INTERVAL = timedelta(hours=1)


class ElectricityPricesDataUpdateCoordinator(DataUpdateCoordinator[ElectricityPricesChannelData]):
    """
    Hold the prices of one channel and fetch them only when some are missing.

    The regular update is a check that costs no request while the known prices are complete.
    """

    config_entry: ElectricityPricesConfigEntry

    time: ElectricityPricesMoment
    """The time the channel shows, the same until the next pass. Whatever depends on "now" reads it here."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ElectricityPricesConfigEntry,
        subentry: ConfigSubentry,
        provider: ElectricityPricesProvider,
        store: ElectricityPricesPriceStore,
        time_shift: ElectricityPricesTimeShift | None = None,
    ) -> None:
        """Set up the coordinator for one channel of a config entry, on real time unless it is shifted."""
        super().__init__(
            hass,
            LOGGER,
            name=f"{DOMAIN} ({provider.name})",
            config_entry=config_entry,
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
        self.subentry = subentry
        self.provider = provider
        self._store = store
        self._time_shift = time_shift or ElectricityPricesTimeShift()
        self._timezone: tzinfo = dt_util.get_default_time_zone()
        self._market_timezone: tzinfo = self._timezone
        self._not_before: datetime | None = None
        self._bridging = False

    def _read_clock(self) -> ElectricityPricesMoment:
        """
        Return the time the channel shows now.

        Raises:
            UpdateFailed: If the shifted date does not exist.

        """
        shown = self._time_shift.resolve(dt_util.utcnow().astimezone(self._timezone))
        if shown is None:
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="date_does_not_exist")
        return ElectricityPricesMoment(shown)

    @callback
    def async_start_clock(self) -> CALLBACK_TYPE:
        """Let the entities write their state at every quarter hour; return the function that stops it."""

        @callback
        def _quarter_started(_now: datetime) -> None:
            try:
                self.time = self._read_clock()
            except UpdateFailed as exception:
                self.async_set_update_error(exception)
            else:
                self.async_update_listeners()

        return async_track_utc_time_change(self.hass, _quarter_started, minute=range(0, 60, 15), second=0)

    async def _async_setup(self) -> None:
        """Load the timezones, which reads files the first time, and the prices known before a restart."""
        name = self.subentry.data.get(CONF_TIMEZONE)
        if name and (timezone := await dt_util.async_get_time_zone(name)):
            self._timezone = timezone
        self._market_timezone = await dt_util.async_get_time_zone(MARKET_TIMEZONE) or self._timezone
        if stored := self._store.get(self.subentry.subentry_id):
            self.data = ElectricityPricesChannelData.from_intervals(stored, self._timezone)

    async def _async_update_data(self) -> ElectricityPricesChannelData:
        """
        Return the known prices, completed by a request when some are missing.

        Prices stay valid when a later request fails, so a failure only counts once none is known for now.

        Raises:
            ConfigEntryAuthFailed: If the credentials were rejected; triggers reauth.
            UpdateFailedUnreachable: If nothing answered and no price is known for now.
            UpdateFailed: If the request failed for any other reason and no price is known for now.

        """
        self.time = self._read_clock()
        now = self.time.now()
        known: ElectricityPricesChannelData | None = self.data
        if known is not None and not self._is_fetch_due(known, now):
            return known

        try:
            intervals = await self.provider.async_get_prices(
                self.subentry.data[CONF_CHANNEL_ID],
                midnight(now, self._timezone, -HISTORY_DAYS),
                midnight(now, self._timezone, 2),
            )
        except ElectricityPricesApiClientAuthenticationError as exception:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="authentication_failed",
            ) from exception
        except ElectricityPricesApiClientError as exception:
            if known is None or known.interval_at(now) is None:
                raise self._update_failed(exception) from exception
            if isinstance(exception, ElectricityPricesApiClientRateLimitError):
                self._not_before = dt_util.utcnow() + timedelta(seconds=_bounded(exception.retry_after))
            if not self._bridging:
                LOGGER.info("Using the known prices, %s did not deliver new ones: %s", self.provider.name, exception)
            self._bridging = True
            return known

        self._bridging = False
        self._not_before = None if intervals else dt_util.utcnow() + EMPTY_RETRY_INTERVAL
        data = ElectricityPricesChannelData.from_intervals(intervals, self._timezone)
        if intervals:
            await self._store.async_set(self.subentry.subentry_id, data.intervals)
        return data

    def _is_fetch_due(self, known: ElectricityPricesChannelData, now: datetime) -> bool:
        """Return whether prices are missing that the source should have by now."""
        # The wait is between real requests, whatever time the channel shows.
        if self._not_before is not None and dt_util.utcnow() < self._not_before:
            return False
        if not known.covers_until(known.midnight(now, 1)):
            return True
        market = now.astimezone(self._market_timezone)
        is_published = market.date() == now.astimezone(self._timezone).date() and market.time() >= PUBLICATION_TIME
        return is_published and not known.covers_until(known.midnight(now, 2))

    def _update_failed(self, exception: ElectricityPricesApiClientError) -> UpdateFailed:
        """Return the failure Home Assistant expects for an exception of the provider."""
        placeholders = {"provider": self.provider.name}
        if isinstance(exception, ElectricityPricesApiClientRateLimitError):
            return UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                translation_placeholders=placeholders,
                retry_after=_bounded(exception.retry_after),
            )
        if isinstance(exception, ElectricityPricesApiClientCommunicationError):
            return UpdateFailedUnreachable(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders=placeholders,
            )
        return UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="update_failed",
            translation_placeholders={**placeholders, "error": str(exception)},
        )


def _bounded(seconds: float) -> float:
    """Keep the wait a source asks for between a few seconds and an hour."""
    return max(min(seconds, MAX_RETRY_AFTER), MIN_RETRY_AFTER)
