"""Form schemas for the electricity_prices config, options and reauth flows."""

from custom_components.electricity_prices.config_flow_handler.schemas.config import (
    CONF_CONFIRM,
    CONF_CONFIRM_REPLACE,
    CONF_HOMES,
    CONF_SERVICE_SLOT,
    CONF_SOURCE_HOME,
    CONF_SOURCE_TARGET,
    get_credentials_schema,
    get_home_name_schema,
    get_home_schema,
    get_homes_schema,
    get_services_schema,
    get_source_home_schema,
)
from custom_components.electricity_prices.config_flow_handler.schemas.options import (
    get_blueprints_schema,
    get_chart_data_export_schema,
    get_display_settings_schema,
    get_options_init_schema,
    get_reset_to_defaults_schema,
)
from custom_components.electricity_prices.config_flow_handler.schemas.overrides import ConfigOverrides
from custom_components.electricity_prices.config_flow_handler.schemas.periods import (
    get_best_price_schema,
    get_peak_price_schema,
)
from custom_components.electricity_prices.config_flow_handler.schemas.price_classification import (
    get_price_level_schema,
    get_price_rating_schema,
    get_volatility_schema,
)
from custom_components.electricity_prices.config_flow_handler.schemas.price_components import (
    CONF_COMPONENTS,
    CONF_FIRST_DAY,
    FEED_IN_KINDS_LABELS,
    from_form,
    get_bare_price_schema,
    get_feed_in_schema,
    get_first_day_schema,
    get_price_components_schema,
    get_price_forecast_schema,
    kind_label,
    to_form,
)
from custom_components.electricity_prices.config_flow_handler.schemas.price_trend import get_price_trend_schema

__all__ = [
    "CONF_COMPONENTS",
    "CONF_CONFIRM",
    "CONF_CONFIRM_REPLACE",
    "CONF_FIRST_DAY",
    "CONF_HOMES",
    "CONF_SERVICE_SLOT",
    "CONF_SOURCE_HOME",
    "CONF_SOURCE_TARGET",
    "FEED_IN_KINDS_LABELS",
    "ConfigOverrides",
    "from_form",
    "get_bare_price_schema",
    "get_best_price_schema",
    "get_blueprints_schema",
    "get_chart_data_export_schema",
    "get_credentials_schema",
    "get_display_settings_schema",
    "get_feed_in_schema",
    "get_first_day_schema",
    "get_home_name_schema",
    "get_home_schema",
    "get_homes_schema",
    "get_options_init_schema",
    "get_peak_price_schema",
    "get_price_components_schema",
    "get_price_forecast_schema",
    "get_price_level_schema",
    "get_price_rating_schema",
    "get_price_trend_schema",
    "get_reset_to_defaults_schema",
    "get_services_schema",
    "get_source_home_schema",
    "get_volatility_schema",
    "kind_label",
    "to_form",
]
