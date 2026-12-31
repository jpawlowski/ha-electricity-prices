"""
Service actions of the Electricity Prices integration.

Each action lives in a module named after it (get_chartdata.py, find_cheapest_block.py, plan_charging.py, …).
Shared code: helpers.py (entry and data lookup) and relaxation.py;
logic/charging/ holds the planners behind plan_charging and plan_battery. debug_clear_tomorrow is registered only with
ELECTRICITY_PRICES_DEV=1.
"""

import os
from typing import TYPE_CHECKING

from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.utils.chart_data import CHARTDATA_SERVICE_SCHEMA
from homeassistant.core import SupportsResponse, callback

from .automation_memory import (
    CHANGE_AUTOMATION_MEMORY_SERVICE_NAME,
    CHANGE_AUTOMATION_MEMORY_SERVICE_SCHEMA,
    GET_AUTOMATION_MEMORY_SERVICE_NAME,
    GET_AUTOMATION_MEMORY_SERVICE_SCHEMA,
    handle_change_automation_memory,
    handle_get_automation_memory,
)
from .find_cheapest_block import (
    FIND_CHEAPEST_BLOCK_SERVICE_NAME,
    FIND_CHEAPEST_BLOCK_SERVICE_SCHEMA,
    handle_find_cheapest_block,
)
from .find_cheapest_hours import (
    FIND_CHEAPEST_HOURS_SERVICE_NAME,
    FIND_CHEAPEST_HOURS_SERVICE_SCHEMA,
    handle_find_cheapest_hours,
)
from .find_cheapest_schedule import (
    FIND_CHEAPEST_SCHEDULE_SERVICE_NAME,
    FIND_CHEAPEST_SCHEDULE_SERVICE_SCHEMA,
    handle_find_cheapest_schedule,
)
from .find_most_expensive_block import (
    FIND_MOST_EXPENSIVE_BLOCK_SERVICE_NAME,
    FIND_MOST_EXPENSIVE_BLOCK_SERVICE_SCHEMA,
    handle_find_most_expensive_block,
)
from .find_most_expensive_hours import (
    FIND_MOST_EXPENSIVE_HOURS_SERVICE_NAME,
    FIND_MOST_EXPENSIVE_HOURS_SERVICE_SCHEMA,
    handle_find_most_expensive_hours,
)
from .find_wind_and_sun_block import (
    FIND_WIND_AND_SUN_BLOCK_SERVICE_NAME,
    FIND_WIND_AND_SUN_BLOCK_SERVICE_SCHEMA,
    handle_find_wind_and_sun_block,
)
from .forget_appliance_runs import (
    FORGET_APPLIANCE_RUNS_SERVICE_NAME,
    FORGET_APPLIANCE_RUNS_SERVICE_SCHEMA,
    handle_forget_appliance_runs,
)
from .get_apexcharts_yaml import APEXCHARTS_SERVICE_SCHEMA, APEXCHARTS_YAML_SERVICE_NAME, handle_apexcharts_yaml
from .get_appliance_estimate import (
    GET_APPLIANCE_ESTIMATE_SERVICE_NAME,
    GET_APPLIANCE_ESTIMATE_SERVICE_SCHEMA,
    handle_get_appliance_estimate,
)
from .get_chartdata import CHARTDATA_SERVICE_NAME, handle_chartdata
from .get_dashboard_yaml import DASHBOARD_SERVICE_SCHEMA, DASHBOARD_YAML_SERVICE_NAME, handle_dashboard_yaml
from .get_price import GET_PRICE_SERVICE_NAME, GET_PRICE_SERVICE_SCHEMA, handle_get_price
from .plan_battery import PLAN_BATTERY_SERVICE_NAME, PLAN_BATTERY_SERVICE_SCHEMA, handle_plan_battery
from .plan_charging import PLAN_CHARGING_SERVICE_NAME, PLAN_CHARGING_SERVICE_SCHEMA, handle_plan_charging
from .record_appliance_run import (
    RECORD_APPLIANCE_RUN_SERVICE_NAME,
    RECORD_APPLIANCE_RUN_SERVICE_SCHEMA,
    handle_record_appliance_run,
)
from .refresh_user_data import (
    REFRESH_USER_DATA_SERVICE_NAME,
    REFRESH_USER_DATA_SERVICE_SCHEMA,
    handle_refresh_user_data,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

__all__ = [
    "async_setup_services",
]

# Check if running in development mode (DevContainer)
_IS_DEV_MODE = os.environ.get("ELECTRICITY_PRICES_DEV") == "1"


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Set up services for Electricity Prices integration."""
    hass.services.async_register(
        DOMAIN,
        APEXCHARTS_YAML_SERVICE_NAME,
        handle_apexcharts_yaml,
        schema=APEXCHARTS_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        DASHBOARD_YAML_SERVICE_NAME,
        handle_dashboard_yaml,
        schema=DASHBOARD_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        CHARTDATA_SERVICE_NAME,
        handle_chartdata,
        schema=CHARTDATA_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        GET_PRICE_SERVICE_NAME,
        handle_get_price,
        schema=GET_PRICE_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_CHEAPEST_BLOCK_SERVICE_NAME,
        handle_find_cheapest_block,
        schema=FIND_CHEAPEST_BLOCK_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_CHEAPEST_HOURS_SERVICE_NAME,
        handle_find_cheapest_hours,
        schema=FIND_CHEAPEST_HOURS_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_CHEAPEST_SCHEDULE_SERVICE_NAME,
        handle_find_cheapest_schedule,
        schema=FIND_CHEAPEST_SCHEDULE_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_MOST_EXPENSIVE_BLOCK_SERVICE_NAME,
        handle_find_most_expensive_block,
        schema=FIND_MOST_EXPENSIVE_BLOCK_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_MOST_EXPENSIVE_HOURS_SERVICE_NAME,
        handle_find_most_expensive_hours,
        schema=FIND_MOST_EXPENSIVE_HOURS_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FIND_WIND_AND_SUN_BLOCK_SERVICE_NAME,
        handle_find_wind_and_sun_block,
        schema=FIND_WIND_AND_SUN_BLOCK_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        PLAN_CHARGING_SERVICE_NAME,
        handle_plan_charging,
        schema=PLAN_CHARGING_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        GET_AUTOMATION_MEMORY_SERVICE_NAME,
        handle_get_automation_memory,
        schema=GET_AUTOMATION_MEMORY_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        CHANGE_AUTOMATION_MEMORY_SERVICE_NAME,
        handle_change_automation_memory,
        schema=CHANGE_AUTOMATION_MEMORY_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        PLAN_BATTERY_SERVICE_NAME,
        handle_plan_battery,
        schema=PLAN_BATTERY_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        REFRESH_USER_DATA_SERVICE_NAME,
        handle_refresh_user_data,
        schema=REFRESH_USER_DATA_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        RECORD_APPLIANCE_RUN_SERVICE_NAME,
        handle_record_appliance_run,
        schema=RECORD_APPLIANCE_RUN_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        GET_APPLIANCE_ESTIMATE_SERVICE_NAME,
        handle_get_appliance_estimate,
        schema=GET_APPLIANCE_ESTIMATE_SERVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        FORGET_APPLIANCE_RUNS_SERVICE_NAME,
        handle_forget_appliance_runs,
        schema=FORGET_APPLIANCE_RUNS_SERVICE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    # Debug services - only available in DevContainer (ELECTRICITY_PRICES_DEV=1)
    if _IS_DEV_MODE:
        from .debug_clear_tomorrow import (  # noqa: PLC0415 - Conditional import for dev-only service
            DEBUG_CLEAR_TOMORROW_SERVICE_NAME,
            DEBUG_CLEAR_TOMORROW_SERVICE_SCHEMA,
            handle_debug_clear_tomorrow,
        )

        hass.services.async_register(
            DOMAIN,
            DEBUG_CLEAR_TOMORROW_SERVICE_NAME,
            handle_debug_clear_tomorrow,
            schema=DEBUG_CLEAR_TOMORROW_SERVICE_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
