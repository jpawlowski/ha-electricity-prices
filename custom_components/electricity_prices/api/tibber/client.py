"""Client for Tibber's GraphQL API."""

import asyncio
import math
from typing import Any

import aiohttp
from aiohttp import hdrs

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
)

API_URL = "https://api.tibber.com/v1-beta/gql"
REQUEST_TIMEOUT = 25
DEFAULT_RETRY_AFTER = 60.0

_PRICE_FIELDS = "startsAt total energy tax currency level"

ACCOUNT_QUERY = """
query {
  viewer {
    userId
    homes {
      id
      appNickname
      timeZone
      address { address1 city }
      currentSubscription { status validFrom validTo }
    }
  }
}
"""

PRICES_QUERY = f"""
query ($home: ID!, $after: String!, $first: Int!) {{
  viewer {{
    home(id: $home) {{
      currentSubscription {{
        priceInfoRange(resolution: QUARTER_HOURLY, first: $first, after: $after) {{
          edges {{ node {{ {_PRICE_FIELDS} }} }}
        }}
        priceInfo(resolution: QUARTER_HOURLY) {{
          today {{ {_PRICE_FIELDS} }}
          tomorrow {{ {_PRICE_FIELDS} }}
        }}
      }}
    }}
  }}
}}
"""


def _retry_after(value: object) -> float:
    """Return the seconds a Retry-After value asks to wait, or the default when it is missing or not a number."""
    try:
        seconds = float(str(value))
    except ValueError:
        return DEFAULT_RETRY_AFTER
    return seconds if math.isfinite(seconds) and seconds >= 0 else DEFAULT_RETRY_AFTER


def _raise_for_status(response: aiohttp.ClientResponse) -> None:
    """
    Translate an unsuccessful HTTP status.

    Only 401 counts as rejected credentials: Tibber also answers 403 while the token is fine, and asking
    the user for a new one would not help.
    """
    if response.status == 401:
        msg = "Tibber rejected the access token"
        raise ElectricityPricesApiClientAuthenticationError(msg)
    if response.status == 429:
        msg = "Tibber asked for fewer requests"
        raise ElectricityPricesApiClientRateLimitError(msg, _retry_after(response.headers.get(hdrs.RETRY_AFTER)))
    if response.status >= 400:
        msg = f"Tibber answered with HTTP status {response.status}"
        raise ElectricityPricesApiClientError(msg)


def _raise_for_graphql_error(error: object) -> None:
    """Translate the first error of a GraphQL response, which arrives with HTTP status 200."""
    details = error if isinstance(error, dict) else {}
    extensions = details.get("extensions") or {}
    code = extensions.get("code")
    if code == "UNAUTHENTICATED":
        msg = "Tibber rejected the access token"
        raise ElectricityPricesApiClientAuthenticationError(msg)
    if code in {"RATE_LIMITED", "TOO_MANY_REQUESTS"}:
        msg = "Tibber asked for fewer requests"
        raise ElectricityPricesApiClientRateLimitError(msg, _retry_after(extensions.get("retryAfter")))
    msg = f"Tibber answered with an error: {details.get('message', 'unknown')} ({code or 'no code'})"
    raise ElectricityPricesApiClientError(msg)


class ElectricityPricesTibberClient:
    """Send queries to Tibber and translate what goes wrong."""

    def __init__(self, session: aiohttp.ClientSession, access_token: str, user_agent: str) -> None:
        """Keep the session and the headers every request carries."""
        self._session = session
        self._headers = {
            hdrs.AUTHORIZATION: f"Bearer {access_token}",
            hdrs.ACCEPT: "application/json",
            hdrs.USER_AGENT: user_agent,
        }

    async def async_get_account(self) -> dict[str, Any]:
        """Return the `viewer` object with the account's homes and their contracts."""
        return await self._async_query(ACCOUNT_QUERY)

    async def async_get_prices(self, home_id: str, after: str, first: int) -> dict[str, Any]:
        """Return the `viewer` object with the prices of one home."""
        return await self._async_query(PRICES_QUERY, {"home": home_id, "after": after, "first": first})

    async def _async_query(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """
        Send one query.

        Returns:
            The `viewer` object of the response.

        Raises:
            ElectricityPricesApiClientAuthenticationError: If Tibber rejects the token.
            ElectricityPricesApiClientRateLimitError: If Tibber asks for fewer requests.
            ElectricityPricesApiClientCommunicationError: If Tibber does not answer.
            ElectricityPricesApiClientError: If Tibber answers with an error or without data.

        """
        try:
            async with (
                asyncio.timeout(REQUEST_TIMEOUT),
                self._session.post(
                    API_URL,
                    headers=self._headers,
                    json={"query": query, "variables": variables or {}},
                ) as response,
            ):
                _raise_for_status(response)
                payload = await response.json()
        except TimeoutError as exception:
            msg = "Tibber did not answer in time"
            raise ElectricityPricesApiClientCommunicationError(msg) from exception
        except (aiohttp.ContentTypeError, ValueError) as exception:
            msg = "Tibber answered with something other than JSON"
            raise ElectricityPricesApiClientError(msg) from exception
        except (aiohttp.ClientError, OSError) as exception:
            msg = f"Tibber could not be reached: {exception}"
            raise ElectricityPricesApiClientCommunicationError(msg) from exception

        if errors := payload.get("errors"):
            _raise_for_graphql_error(errors[0])
        viewer = (payload.get("data") or {}).get("viewer")
        if not viewer:
            msg = "Tibber answered without data"
            raise ElectricityPricesApiClientError(msg)
        return viewer
