"""
Tibber GraphQL API client package.

This package handles all communication with Tibber's GraphQL API:
- GraphQL query construction and execution
- Authentication and session management
- Error handling
- Response parsing and validation

Main components:
- client.py: ElectricityPricesApiClient (aiohttp-based GraphQL client)
- queries.py: GraphQL query definitions
- exceptions.py: API-specific error classes
- helpers.py: Response parsing utilities
"""

from .client import ElectricityPricesApiClient
from .exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
)

__all__ = [
    "ElectricityPricesApiClient",
    "ElectricityPricesApiClientAuthenticationError",
    "ElectricityPricesApiClientCommunicationError",
    "ElectricityPricesApiClientError",
    "ElectricityPricesApiClientPermissionError",
    "ElectricityPricesApiClientRateLimitError",
    "ElectricityPricesApiClientTransientError",
    "ElectricityPricesApiClientUnreachableError",
]
