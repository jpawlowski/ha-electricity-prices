"""
Config flow for Electricity Prices integration.

This module serves as the entry point for Home Assistant's config flow discovery.
The actual implementation is in the config_flow_handler package.
"""

from .config_flow_handler.user_flow import ElectricityPricesConfigFlowHandler as ConfigFlow

__all__ = ["ConfigFlow"]
