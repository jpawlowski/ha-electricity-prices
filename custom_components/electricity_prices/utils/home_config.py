"""The settings and identity of one home."""

from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api import FORECAST_SOURCE, WIND_SUN_REGIONS
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.const import (
    CONF_ENERGY_DASHBOARD,
    CONF_FEED_IN,
    CONF_FORECAST_SERVER,
    CONF_HOME,
    CONF_HOME_ID,
    CONF_HOME_KEY,
    CONF_HOURLY_BILLING,
    CONF_OPTIONS,
    CONF_PRICE_FORECAST,
    CONF_WIND_SUN,
    COUNTRY_CURRENCY,
    DOMAIN,
    SUBENTRY_TYPE_HOME,
    get_default_currency_for_country,
)
from custom_components.electricity_prices.logic.feed_in_periods import DEFAULT_MIN_PERIOD_LENGTH, DEFAULT_SHARE
from custom_components.electricity_prices.logic.price.components import (
    ElectricityPricesComponent,
    ElectricityPricesFeedInModel,
    ElectricityPricesPriceModel,
)
from homeassistant.core import callback
from homeassistant.util import dt as dt_util, ulid as ulid_util

from .price_settings import ElectricityPricesFeesPlace, price_model_of
from .providers import get_provider, source_name

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from datetime import tzinfo

    from custom_components.electricity_prices.api import ElectricityPricesPriceBasis, ElectricityPricesProvider
    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone
    from homeassistant.config_entries import ConfigEntry, ConfigSubentry
    from homeassistant.core import HomeAssistant


def country_of(home: Mapping[str, Any]) -> str | None:
    """Return the country of a home as its source described it, from its currency where that does not tell it."""
    if country := home.get("country"):
        return country.upper()
    countries = [country for country, currency in COUNTRY_CURRENCY.items() if currency == home.get("currency")]
    return countries[0] if len(countries) == 1 else None


def zone_of(home: Mapping[str, Any]) -> str | None:
    """Return the code of the price zone of a home, or None if its source does not tell it."""
    return str((home.get("details") or {}).get("price_area_code") or "").upper() or None


def household_country(
    home: Mapping[str, Any], provider: type[ElectricityPricesProvider], ha_country: str | None
) -> str | None:
    """
    Return the country a household is in.

    A price zone of several countries names one of them as the country of its homes. Where Home Assistant says it is in
    another of them, the home is taken to be there.

    Args:
        home: The home as its source described it.
        provider: The source.
        ha_country: The country set in Home Assistant.

    """
    zone = ZONES.get(zone_of(home) or "") if provider.offers_zones else None
    return ha_country if zone and ha_country in zone.further_countries else country_of(home)


def fees_place(
    home: Mapping[str, Any], provider: type[ElectricityPricesProvider], ha_country: str | None
) -> ElectricityPricesFeesPlace:
    """Return where a home, as its source described it, pays its fees; the arguments are those of `household_country()`."""
    return ElectricityPricesFeesPlace(
        household_country(home, provider, ha_country),
        zone_of(home),
        home.get("currency") or get_default_currency_for_country(home.get("country")),
    )


class ElectricityPricesHomeConfig:
    """
    What Home Assistant stores about one home: which one it is, how its source named it, and its settings.

    A home is a subentry of its account's config entry, and this is the only place that knows it. Every property
    reads anew, because Home Assistant changes a subentry in place, so a changed setting shows at once.
    """

    def __init__(self, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        """Read the home from its subentry of the account's entry."""
        self._entry = entry
        self._subentry = subentry

    @property
    def options(self) -> Mapping[str, Any]:
        """Return the settings of the home."""
        return self._subentry.data[CONF_OPTIONS]

    @property
    def subentry_id(self) -> str:
        """Return the ID of the home's subentry, which its devices, entities and storage belong to."""
        return self._subentry.subentry_id

    @property
    def home_id(self) -> str:
        """Return the ID of the home at its price source."""
        return self._subentry.data[CONF_HOME_ID]

    @property
    def key(self) -> str:
        """
        Return what tells the home apart from every other of its entry, for good.

        `home_id` cannot: several homes can be in one price zone. See `new_home_key()`.
        """
        return _key_of(self._subentry.data)

    @property
    def home(self) -> Mapping[str, Any]:
        """Return the home as the price source described it when it was added (`ElectricityPricesHome.as_dict()`)."""
        return self._subentry.data[CONF_HOME]

    @property
    def title(self) -> str:
        """Return what the user calls the home."""
        return self._subentry.title

    @property
    def provider(self) -> type[ElectricityPricesProvider]:
        """Return the price source of the home."""
        return get_provider(self._entry)

    @property
    def data_credit(self) -> str:
        """Return who the attribution has to name for the prices of the home."""
        return self.provider.credit(self._entry.data)

    def source_name(self, language: str) -> str:
        """Return what users call the price source of the home."""
        return source_name(self.provider, language)

    @property
    def time_zone(self) -> tzinfo:
        """Return the time zone of the home, known before anything was fetched."""
        name = self.home["timezone"]
        return ZoneInfo(name) if name else dt_util.get_default_time_zone()

    @property
    def price_basis(self) -> ElectricityPricesPriceBasis:
        """Return what the prices of the source contain for this home."""
        return self.provider.price_basis(self.country)

    @property
    def country(self) -> str | None:
        """Return the country of the home, from its currency where the source does not tell it."""
        return country_of(self.home)

    def fees_place(self, ha_country: str | None) -> ElectricityPricesFeesPlace:
        """Return where the household pays its fees, given the country set in Home Assistant."""
        return fees_place(self.home, self.provider, ha_country)

    def price_model(self, ha_country: str | None) -> ElectricityPricesPriceModel:
        """Return how the price to pay follows from the one of the source, given the country set in Home Assistant."""
        return price_model_of(self.options, self.price_basis, self.fees_place(ha_country))

    @property
    def bills_hourly(self) -> bool:
        """Return whether the household pays the mean of each clock hour instead of the price of each quarter hour."""
        return bool(self.options.get(CONF_HOURLY_BILLING))

    @property
    def averages_hours(self) -> bool:
        """Return whether any price of the home needs whole clock hours."""
        return self.bills_hourly or ((feed_in := self.feed_in_model) is not None and feed_in.hourly)

    @property
    def feed_in_model(self) -> ElectricityPricesFeedInModel | None:
        """Return what the household gets for feeding into the grid, or None if it does not."""
        options = self.options.get(CONF_FEED_IN) or {}
        if not options.get("enabled"):
            return None
        return ElectricityPricesFeedInModel(
            components=tuple(map(ElectricityPricesComponent.from_dict, options.get("components") or ())),
            stops_when_negative=bool(options.get("stops_when_negative")),
            never_negative=bool(options.get("never_negative")),
            hourly=bool(options.get("hourly")),
        )

    @property
    def feed_in_period_settings(self) -> dict[str, int]:
        """Return the settings of the best times to feed in, as `find_feed_in_periods()` takes them."""
        options = self.options.get(CONF_FEED_IN) or {}
        return {
            "min_length": int(options.get("period_min_length", DEFAULT_MIN_PERIOD_LENGTH)),
            "share": int(options.get("period_share", DEFAULT_SHARE)),
        }

    @property
    def forecast_zone(self) -> ElectricityPricesZone | None:
        """
        Return the bidding zone a forecast would be for, or None if none can be turned into the price of the home.

        That needs a source that tells the price at the exchange, and a zone the forecast covers: the one the source
        names, else the only one of the country, billed in the currency of the zone.
        """
        if not self.price_basis.has_exchange_price:
            return None
        if (zone := ZONES.get(zone_of(self.home) or "")) is None:
            of_country = [each for each in ZONES.values() if each.country == self.country]
            zone = of_country[0] if len(of_country) == 1 else None
        if zone is None or zone.code not in FORECAST_SOURCE.zones:
            return None
        return zone if self.home.get("currency") in (None, zone.currency) else None

    @property
    def forecast_server(self) -> str | None:
        """Return the address of the server to ask for a price forecast, or None if the home wants or gets none."""
        options = self.options.get(CONF_PRICE_FORECAST) or {}
        if not options.get("enabled") or self.forecast_zone is None:
            return None
        return options.get(CONF_FORECAST_SERVER) or FORECAST_SOURCE.default_server

    def wind_sun_region(self, ha_country: str | None) -> str | None:
        """
        Return the country whose forecast of wind and sun applies to the home, or None if there is none.

        Args:
            ha_country: The country set in Home Assistant.

        """
        country = household_country(self.home, self.provider, ha_country)
        return country if country in WIND_SUN_REGIONS else None

    @property
    def wind_sun_enabled(self) -> bool:
        """Return whether the user turned the forecast of wind and sun on."""
        return bool((self.options.get(CONF_WIND_SUN) or {}).get("enabled"))

    @property
    def unique_id(self) -> str:
        """Return what every unique ID of the home starts with: source, account and the key of the home."""
        return f"{self._entry.unique_id}_{self.key}"


def iter_home_configs(entry: ConfigEntry) -> Iterator[ElectricityPricesHomeConfig]:
    """Yield the homes of an account in a stable order, so entities are created the same way after every restart."""
    for subentry in sorted(entry.subentries.values(), key=lambda item: item.subentry_id):
        if subentry.subentry_type == SUBENTRY_TYPE_HOME:
            yield ElectricityPricesHomeConfig(entry, subentry)


def several_homes(hass: HomeAssistant) -> bool:
    """Return whether more than one home is set up, in all accounts together."""
    homes = (home for entry in hass.config_entries.async_entries(DOMAIN) for home in iter_home_configs(entry))
    return len(list(homes)) > 1


def uses_energy_dashboard(hass: HomeAssistant, home: ElectricityPricesHomeConfig) -> bool:
    """
    Return whether the Energy dashboard of Home Assistant describes this home.

    It describes one house. As long as nobody has said which, that is the only home, and none of several.
    """
    if (answer := home.options.get(CONF_ENERGY_DASHBOARD)) is not None:
        return bool(answer)
    return not several_homes(hass)


@callback
def release_energy_dashboard(hass: HomeAssistant, subentry_id: str) -> None:
    """Take the Energy dashboard from every other home, once a home is said to be the one house it describes."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        for home in list(iter_home_configs(entry)):
            if home.subentry_id == subentry_id or not home.options.get(CONF_ENERGY_DASHBOARD):
                continue
            subentry = entry.subentries[home.subentry_id]
            options = {**subentry.data[CONF_OPTIONS], CONF_ENERGY_DASHBOARD: False}
            hass.config_entries.async_update_subentry(entry, subentry, data={**subentry.data, CONF_OPTIONS: options})


def home_config_of_view(entry: ConfigEntry, view: ConfigSubentry) -> ElectricityPricesHomeConfig | None:
    """Return the home a time-travel view belongs to, or None if it was removed."""
    return next((home for home in iter_home_configs(entry) if home.key == _key_of(view.data)), None)


def _key_of(data: Mapping[str, Any]) -> str:
    """Return the key of the home that the data of a home or a view names; without one of its own, its ID."""
    return data.get(CONF_HOME_KEY) or data.get(CONF_HOME_ID, "")


def home_reference(home_id: str, key: str) -> dict[str, str]:
    """Return how the data of a home or a view names a home: its ID at the source, and its key where that differs."""
    return {CONF_HOME_ID: home_id} | ({CONF_HOME_KEY: key} if key != home_id else {})


def new_home_key(entry: ConfigEntry, home_id: str) -> str:
    """
    Return the key for a home that is about to be added to an entry.

    The first home in a price zone has the ID of the zone, so it gets the same unique IDs again when it is removed and
    added. Another one gets a key that no home had before, so it never takes over what a removed home left behind.

    Args:
        entry: The entry the home is added to.
        home_id: The ID of the home at its price source.

    """
    if all(home.home_id != home_id for home in iter_home_configs(entry)):
        return home_id
    return f"{home_id}_{ulid_util.ulid_now()}"
