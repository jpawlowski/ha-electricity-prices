"""
GraphQL client for Octopus Energy Germany.

Octopus runs on the Kraken platform, whose schema is public: https://developer.oeg-kraken.energy. The login with email and
password is deprecated there but still the only one customers can use. The queries follow the integration
https://github.com/thecem/octopus_germany (MIT license), which runs with real accounts.
"""

import asyncio
from datetime import datetime, timedelta
import json
import logging
from typing import TYPE_CHECKING, Any

import aiohttp

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_LOGGER = logging.getLogger(__name__)

API_URL = "https://api.oeg-kraken.energy/v1/graphql/"
GRID_FEE_URL = "https://api.backend.octopusenergy.de/v1/graphql/"
REQUEST_TIMEOUT = 25

HTTP_TOO_MANY_REQUESTS = 429
HTTP_SERVER_ERROR = 500

TOO_MANY_REQUESTS = "KT-CT-1199"
FORECAST_UNAVAILABLE = "KT-CT-3956"
# The schema names the first two for the login; the platform uses the third in other countries
WRONG_CREDENTIALS = frozenset({"KT-CT-1134", "KT-CT-1135", "KT-CT-1138"})
TOKEN_REJECTED = frozenset({"KT-CT-1120", "KT-CT-1124", "KT-CT-1139", "KT-CT-1143"})

MODULE_3 = "MODULE_3"

# Tokens last an hour. Used when the answer does not say so, and the margin before the end
TOKEN_LIFETIME = timedelta(minutes=50)
TOKEN_MARGIN = timedelta(minutes=5)

LOGIN = """
mutation Login($email: String!, $password: String!) {
  obtainKrakenToken(input: {email: $email, password: $password}) { token payload }
}
"""

VIEWER = "query Viewer { viewer { id accounts { number } } }"

_RATE = "netUnitRateCentsPerKwh latestGrossUnitRateCentsPerKwh"
_VAT = "grossRateInformation { date rateValidToDate grossRate vatRate }"

ACCOUNT = f"""
query Account($accountNumber: String!) {{
  account(accountNumber: $accountNumber) {{
    allProperties {{
      id
      address
      electricityMalos {{
        maloNumber
        dno {{ code name }}
        agreements {{
          id
          validFrom
          validTo
          isRevoked
          estimatedAnnualConsumption
          product {{ code fullName isTimeOfUse }}
          unitRateInformation {{
            __typename
            ... on SimpleProductUnitRateInformation {{ {_RATE} {_VAT} }}
            ... on TimeOfUseProductUnitRateInformation {{
              rates {{ timeslotName timeslotActivationRules {{ activeFromTime activeToTime }} {_RATE} {_VAT} }}
            }}
          }}
          unitRateForecast {{
            validFrom
            validTo
            unitRateInformation {{
              __typename
              ... on SimpleProductUnitRateInformation {{ latestGrossUnitRateCentsPerKwh }}
              ... on TimeOfUseProductUnitRateInformation {{ rates {{ latestGrossUnitRateCentsPerKwh }} }}
            }}
          }}
        }}
      }}
    }}
  }}
}}
"""

GRID_FEES = """
query GridFees($accountNumber: String!, $gridOperatorCode: String!, $date: Date) {
  variableGridFees(accountNumber: $accountNumber, gridOperatorCode: $gridOperatorCode, date: $date) {
    module
    gridFees {
      gridFeeKwhRateType rateTypeIntervalStart rateTypeIntervalEnd validFrom validTo gridFeeInCentsPerKwh
    }
  }
}
"""


class ElectricityPricesOctopusGermanyClient:
    """The requests of one login, with the token they need."""

    def __init__(
        self,
        email: str,
        password: str,
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        """Store the credentials, without logging in."""
        self._email = email
        self._password = password
        self._session = session
        self._user_agent = user_agent
        self._now = now
        self._token: str | None = None
        self._token_until: datetime | None = None
        self._login_lock = asyncio.Lock()

    async def async_get_viewer(self) -> dict[str, Any]:
        """Return the ID of the login and the numbers of its accounts."""
        data, errors = await self._async_query(API_URL, VIEWER, {})
        viewer = data.get("viewer")
        if not isinstance(viewer, dict) or not viewer.get("id"):
            raise _unusable("the login", errors)
        return viewer

    async def async_get_account(self, account_number: str) -> dict[str, Any]:
        """
        Return the properties of an account with their electricity contracts.

        An agreement whose forecast Octopus could not deliver right now carries `forecastFailed`.
        """
        data, errors = await self._async_query(API_URL, ACCOUNT, {"accountNumber": account_number})
        account = data.get("account")
        if not isinstance(account, dict) or not isinstance(account.get("allProperties"), list):
            raise _unusable("an account", errors)
        for error in errors:
            if _code(error) == FORECAST_UNAVAILABLE:
                _mark_forecast_failed(data, error.get("path"))
        return account

    async def async_get_grid_fees(
        self, account_number: str, grid_operator: str, day: str
    ) -> list[dict[str, Any]] | None:
        """
        Return the grid fees by time of day under § 14a EnWG, empty for an account without module 3.

        None means that the server refused to say. It is another one than the rest of the API, with error codes of its own.
        """
        data, errors = await self._async_query(
            GRID_FEE_URL,
            GRID_FEES,
            {"accountNumber": account_number, "gridOperatorCode": grid_operator, "date": day},
        )
        if errors:
            _LOGGER.warning(
                "Octopus does not say whether the grid fee depends on the time (%s), prices are without it",
                _codes(errors),
            )
            return None
        answer = data.get("variableGridFees") or {}
        # Fees can come along for customers whose grid fee is flat, as under module 1
        return answer.get("gridFees") or [] if answer.get("module") == MODULE_3 else []

    async def _async_query(
        self, url: str, query: str, variables: Mapping[str, str]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Run a query with a valid token, and once more with a new one if the token is refused."""
        token = await self._async_get_token()
        data, errors = await self._async_post(url, query, variables, token)
        if TOKEN_REJECTED.isdisjoint(map(_code, errors)):
            return data, errors
        token = await self._async_get_token(refused=token)
        data, errors = await self._async_post(url, query, variables, token)
        if TOKEN_REJECTED.isdisjoint(map(_code, errors)):
            return data, errors
        msg = f"Octopus refused a new token ({_codes(errors)})"
        raise ElectricityPricesApiClientTransientError(msg)

    async def _async_get_token(self, *, refused: str | None = None) -> str:
        """Return a token that is still valid, logging in for a new one when needed."""
        async with self._login_lock:
            if (
                self._token is not None
                and self._token != refused
                and self._token_until is not None
                and self._now() < self._token_until
            ):
                return self._token
            self._token = None
            data, errors = await self._async_post(
                API_URL, LOGIN, {"email": self._email, "password": self._password}, None
            )
            answer = data.get("obtainKrakenToken") or {}
            token = answer.get("token")
            if not token:
                raise _login_error(errors)
            self._token = token
            self._token_until = self._now() + TOKEN_LIFETIME
            expiry = (answer.get("payload") or {}).get("exp")
            if isinstance(expiry, int | float):
                self._token_until = datetime.fromtimestamp(expiry, self._now().tzinfo) - TOKEN_MARGIN
            return token

    async def _async_post(
        self, url: str, query: str, variables: Mapping[str, str], token: str | None
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """
        Send one query and return its data and its errors; an answer can have both.

        Raises:
            ElectricityPricesApiClientRateLimitError: If Octopus asks to wait.
            ElectricityPricesApiClientUnreachableError: If it does not answer.
            ElectricityPricesApiClientCommunicationError: If the answer is no GraphQL answer.

        """
        headers = {"User-Agent": self._user_agent}
        if token is not None:
            headers["Authorization"] = token
        try:
            async with self._session.post(
                url,
                json={"query": query, "variables": variables},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After", "")
                body = await response.text()
        except TimeoutError as error:
            msg = f"Octopus did not answer within {REQUEST_TIMEOUT} s"
            raise ElectricityPricesApiClientUnreachableError(msg) from error
        except (aiohttp.ClientError, OSError) as error:
            raise ElectricityPricesApiClientUnreachableError(
                ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(exception=error)
            ) from error

        if status == HTTP_TOO_MANY_REQUESTS:
            raise ElectricityPricesApiClientRateLimitError(int(retry_after) if retry_after.isdecimal() else None)
        try:
            answer = json.loads(body)
        except ValueError:
            answer = None
        if status >= HTTP_SERVER_ERROR or not isinstance(answer, dict) or not ("data" in answer or "errors" in answer):
            msg = f"Octopus answered with HTTP {status} and no usable content"
            raise ElectricityPricesApiClientCommunicationError(msg)

        errors = [error for error in answer.get("errors") or [] if isinstance(error, dict)]
        if any(_code(error) == TOO_MANY_REQUESTS for error in errors):
            raise ElectricityPricesApiClientRateLimitError
        return answer.get("data") or {}, errors


def _login_error(errors: list[dict[str, Any]]) -> ElectricityPricesApiClientError:
    """
    Return the reason a login failed.

    Octopus has refused correct logins for days with other codes than the ones for wrong credentials. Asking the user for
    a new password would not help then, and the prices in the pool stay in use.
    """
    msg = f"Octopus refused the login ({_codes(errors)})"
    if any(_code(error) in WRONG_CREDENTIALS for error in errors):
        return ElectricityPricesApiClientAuthenticationError(msg)
    return ElectricityPricesApiClientTransientError(msg)


def _unusable(subject: str, errors: list[dict[str, Any]]) -> ElectricityPricesApiClientTransientError:
    """Return the error for an answer without the data that was asked for."""
    return ElectricityPricesApiClientTransientError(f"Octopus sent no data for {subject} ({_codes(errors)})")


def _code(error: dict[str, Any]) -> str | None:
    """Return the code of a GraphQL error, such as KT-CT-1134."""
    return (error.get("extensions") or {}).get("errorCode")


def _codes(errors: list[dict[str, Any]]) -> str:
    """Return the codes of the errors for a message; their texts could hold personal data."""
    return ", ".join(str(_code(error)) for error in errors) or "no error given"


def _mark_forecast_failed(data: dict[str, Any], path: Any) -> None:
    """Note on the agreement a path leads through that its forecast is missing for now."""
    node: Any = data
    for part in path if isinstance(path, list) else []:
        if part == "unitRateForecast" and isinstance(node, dict):
            node["forecastFailed"] = True
            return
        try:
            node = node[part]
        except KeyError, IndexError, TypeError:
            return
