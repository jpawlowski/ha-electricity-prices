"""Constants for electricity_prices."""

from logging import Logger, getLogger

LOGGER: Logger = getLogger(__package__)

DOMAIN = "electricity_prices"

CONF_PROVIDER = "provider"
CONF_CHANNEL_ID = "channel_id"
CONF_TIMEZONE = "timezone"

SUBENTRY_TYPE_HOME = "home"
