"""
Configuration flow package for UI-based setup.

This package handles all user interaction for integration configuration:
- Initial setup: API token validation, home selection
- Subentry flow: Add time-travel views of a home
- Options flow: Multi-step configuration wizard
- Reauthentication: Token refresh when expired

Flow handlers:
- user_flow.py: Initial setup and reauth
- subentry_flow.py: Add additional homes
- options_flow.py: 6-step configuration wizard

Supporting modules:
- schemas/: Form schema definitions (probatio.Schema), grouped by flow step
- validators/: Input validation and API testing
"""

from custom_components.electricity_prices.config_flow_handler.options_flow import ElectricityPricesOptionsFlowHandler
from custom_components.electricity_prices.config_flow_handler.subentry_flow import ElectricityPricesSubentryFlowHandler
from custom_components.electricity_prices.config_flow_handler.user_flow import ElectricityPricesConfigFlowHandler

__all__ = [
    "ElectricityPricesConfigFlowHandler",
    "ElectricityPricesOptionsFlowHandler",
    "ElectricityPricesSubentryFlowHandler",
]
