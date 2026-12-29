"""Tibber API Client."""

import asyncio
import base64
from datetime import UTC, datetime, timedelta
import logging
import math
import socket
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from custom_components.electricity_prices.api.account import parse_moment
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.api.redaction import REDACT_KEYS, partial_redact, redact_data

from .helpers import flatten_price_info, prepare_headers, verify_graphql_response, verify_response_or_raise
from .queries import ElectricityPricesQueryType

QUARTER_HOUR = timedelta(minutes=15)
MAX_PAGE_SIZE = 672
"""The most prices Tibber sends at once, whatever a query asks for."""

_LOGGER = logging.getLogger(__name__)
_LOGGER_API_DETAILS = logging.getLogger(__name__ + ".details")

TIBBER_REDACT_KEYS = frozenset(
    {
        "address1",
        "address2",
        "address3",
        "appAvatar",
        "appNickname",
        "city",
        "consumptionEan",
        "firstName",
        "gridAreaCode",
        "gridCompany",
        "homeId",
        "lastName",
        "login",
        "mobile",
        "postalCode",
        "productionEan",
        "userId",
    }
)
"""Keys of Tibber's answers that identify a person or place, beside the common ones."""


def calculate_day_before_yesterday_midnight(home_timezone: str | None, now: datetime) -> datetime:
    """
    Calculate day before yesterday midnight in home's timezone.

    CRITICAL: `now` must be REAL TIME, NOT TimeService.now().
    This ensures API boundary calculations are based on actual current time,
    not simulated time from TimeService.

    Args:
        home_timezone: Timezone string (e.g., "Europe/Oslo").
                      If None, falls back to the timezone of `now`.
        now: Current time, aware, in the HA system timezone.

    Returns:
        Timezone-aware datetime for day before yesterday midnight.

    """
    now_in_home_tz = now
    if home_timezone:
        try:
            now_in_home_tz = now.astimezone(ZoneInfo(home_timezone))
        except (KeyError, ValueError, OSError) as error:
            _LOGGER.warning(
                "Invalid timezone %s (%s), falling back to HA system timezone",
                home_timezone,
                error,
            )

    # Calculate day before yesterday midnight
    return (now_in_home_tz - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)


class ElectricityPricesTibberClient:
    """Tibber API Client."""

    def __init__(
        self,
        access_token: str,
        session: aiohttp.ClientSession,
        user_agent: str,
    ) -> None:
        """Tibber API Client."""
        self._access_token = access_token
        self._session = session
        self._user_agent = user_agent
        self._request_semaphore = asyncio.Semaphore(2)  # Max 2 concurrent requests

        # Timeout configuration - more granular control
        self._connect_timeout = 10  # Connection timeout in seconds
        self._request_timeout = 25  # Total request timeout in seconds
        self._socket_connect_timeout = 5  # Socket connection timeout

    async def async_get_viewer_details(self) -> Any:
        """Get comprehensive viewer and home details from Tibber API."""
        return await self._api_wrapper(
            data={
                "query": """
                    {
                        viewer {
                            userId
                            name
                            login
                            accountType
                            homes {
                                id
                                type
                                appNickname
                                appAvatar
                                size
                                timeZone
                                mainFuseSize
                                numberOfResidents
                                primaryHeatingSource
                                hasVentilationSystem
                                address {
                                    address1
                                    address2
                                    address3
                                    postalCode
                                    city
                                    country
                                    latitude
                                    longitude
                                }
                                owner {
                                    id
                                    firstName
                                    lastName
                                    isCompany
                                    name
                                    contactInfo {
                                        email
                                        mobile
                                    }
                                    language
                                }
                                meteringPointData {
                                    consumptionEan
                                    gridCompany
                                    gridAreaCode
                                    priceAreaCode
                                    productionEan
                                    energyTaxType
                                    vatType
                                    estimatedAnnualConsumption
                                }
                                currentSubscription {
                                    id
                                    status
                                    validFrom
                                    validTo
                                    priceInfo {
                                        current {
                                            currency
                                        }
                                    }
                                }
                                features {
                                    realTimeConsumptionEnabled
                                }
                            }
                        }
                    }
                """
            },
            query_type=ElectricityPricesQueryType.USER,
        )

    async def async_get_price_info(self, home_id: str, start_time: datetime) -> list[dict[str, Any]]:
        """
        Return the prices from the day before yesterday to tomorrow, whatever Tibber has of them.

        Args:
            home_id: Home ID to fetch price data for.
            start_time: Midnight of the day before yesterday in the home's time zone.

        Raises:
            ElectricityPricesApiClientError: If the request fails.

        """
        cursor = self._encode_cursor(start_time)
        # The two days before today, which have an hour more or less when the clocks change
        interval_count = int(((start_time + timedelta(days=2)).timestamp() - start_time.timestamp()) // 900)

        # Simple single-home query (no alias needed)
        query = f"""
            {{viewer{{
                home(id: "{home_id}") {{
                    id
                    currentSubscription {{
                        priceInfoRange(resolution:QUARTER_HOURLY, first:{interval_count}, after: "{cursor}") {{
                            pageInfo{{ count }}
                            edges{{node{{
                                startsAt total energy tax level
                            }}}}
                        }}
                        priceInfo(resolution:QUARTER_HOURLY) {{
                            today{{startsAt total energy tax level}}
                            tomorrow{{startsAt total energy tax level}}
                        }}
                    }}
                }}
            }}}}
        """

        _LOGGER.debug("Fetching price info for home %s", partial_redact(home_id))

        data = await self._api_wrapper(
            data={"query": query},
            query_type=ElectricityPricesQueryType.PRICE_INFO,
        )

        # Parse response
        viewer = data.get("viewer", {})
        home = viewer.get("home")

        if not home:
            _LOGGER.warning("Home %s not found in API response", partial_redact(home_id))
            return []

        if home.get("currentSubscription") is None:
            _LOGGER.warning(
                "Home %s has no active subscription - price data will be unavailable",
                partial_redact(home_id),
            )
            return []

        return flatten_price_info(home["currentSubscription"])

    async def async_get_price_info_range(
        self,
        home_id: str,
        start_time: datetime,
        end_time: datetime,
    ) -> list[dict[str, Any]]:
        """
        Return the prices of a range before the day before yesterday, over as many pages as Tibber needs.

        They are quarter hours for any time: four of the same price for an hour from before October 2025.

        Args:
            home_id: Home ID to fetch price data for.
            start_time: Start of the range (inclusive, timezone-aware).
            end_time: End of the range (exclusive, timezone-aware).

        Raises:
            ElectricityPricesApiClientError: If the request fails.

        """
        prices: dict[datetime, dict[str, Any]] = {}
        position = start_time.astimezone(UTC)
        end = end_time.astimezone(UTC)
        page = 0
        while position < end:
            page += 1
            # The cursor counts from its full hour on, so a page can begin with intervals of the one before
            missing = math.ceil((end - position.replace(minute=0, second=0, microsecond=0)) / QUARTER_HOUR)
            nodes = await self._fetch_single_page(
                home_id=home_id,
                cursor=self._encode_cursor(position.astimezone(start_time.tzinfo)),
                requested_count=min(missing, MAX_PAGE_SIZE),
                page=page,
            )
            found = {moment.astimezone(UTC): node for node in nodes if (moment := parse_moment(node.get("startsAt")))}
            reached = max(found, default=position) + QUARTER_HOUR
            if not found or reached <= position:
                break
            prices.update({moment: node for moment, node in found.items() if moment < end})
            position = reached

        _LOGGER_API_DETAILS.debug(
            "Fetched %d historical intervals for home %s over %d page(s)", len(prices), partial_redact(home_id), page
        )
        return [prices[moment] for moment in sorted(prices)]

    async def _fetch_single_page(
        self,
        home_id: str,
        cursor: str,
        requested_count: int,
        page: int,
    ) -> list[dict[str, Any]]:
        """
        Fetch a single page of price intervals.

        Args:
            home_id: Home ID to fetch price data for.
            cursor: Base64-encoded cursor for this page.
            requested_count: Number of intervals to request.
            page: Page number (for logging).

        Returns:
            The intervals, none if there is no data.

        """
        query = f"""
            {{viewer{{
                home(id: "{home_id}") {{
                    id
                    currentSubscription {{
                        priceInfoRange(resolution:QUARTER_HOURLY, first:{requested_count}, after: "{cursor}") {{
                            edges{{
                                node{{
                                    startsAt total energy tax level
                                }}
                            }}
                        }}
                    }}
                }}
            }}}}
        """

        _LOGGER_API_DETAILS.debug(
            "Fetching historical price info for home %s (page %d): %d intervals from cursor %s",
            partial_redact(home_id),
            page,
            requested_count,
            cursor,
        )

        data = await self._api_wrapper(
            data={"query": query},
            query_type=ElectricityPricesQueryType.PRICE_INFO_RANGE,
        )

        # Parse response
        viewer = data.get("viewer", {})
        home = viewer.get("home")

        if not home:
            _LOGGER.warning("Home %s not found in API response", partial_redact(home_id))
            return []

        if "currentSubscription" not in home or home["currentSubscription"] is None:
            _LOGGER.warning(
                "Home %s has no active subscription - price data will be unavailable", partial_redact(home_id)
            )
            return []

        price_info_range = home["currentSubscription"].get("priceInfoRange") or {}
        return [edge["node"] for edge in price_info_range.get("edges") or [] if "node" in edge]

    def _encode_cursor(self, timestamp: datetime) -> str:
        """
        Encode a timestamp as base64 cursor for GraphQL API.

        Args:
            timestamp: Timezone-aware datetime to encode.

        Returns:
            Base64-encoded ISO timestamp string.

        """
        iso_string = timestamp.isoformat()
        return base64.b64encode(iso_string.encode()).decode()

    async def _make_request(
        self,
        headers: dict[str, str],
        data: dict,
        query_type: ElectricityPricesQueryType,
    ) -> dict[str, Any]:
        """Make an API request with comprehensive error handling for network issues."""
        _LOGGER_API_DETAILS.debug("Making API request for query type %s", query_type.value)

        try:
            # More granular timeout configuration for better network failure handling
            timeout = aiohttp.ClientTimeout(
                total=self._request_timeout,  # Total request timeout: 25s
                connect=self._connect_timeout,  # Connection timeout: 10s
                sock_connect=self._socket_connect_timeout,  # Socket connection: 5s
            )

            response = await self._session.request(
                method="POST",
                url="https://api.tibber.com/v1-beta/gql",
                headers=headers,
                json=data,
                timeout=timeout,
            )

            verify_response_or_raise(response)
            response_json = await response.json()
            if _LOGGER_API_DETAILS.isEnabledFor(logging.DEBUG):
                _LOGGER_API_DETAILS.debug(
                    "Received API response: %s", redact_data(response_json, REDACT_KEYS | TIBBER_REDACT_KEYS)
                )

            await verify_graphql_response(response_json, query_type)

            return response_json["data"]

        except TimeoutError as error:
            raise ElectricityPricesApiClientUnreachableError(
                ElectricityPricesApiClientCommunicationError.TIMEOUT_ERROR.format(exception=str(error))
            ) from error

        except (aiohttp.ClientResponseError, aiohttp.ClientSSLError) as error:
            raise ElectricityPricesApiClientCommunicationError(
                ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(exception=str(error))
            ) from error

        except aiohttp.ClientError as error:
            raise ElectricityPricesApiClientUnreachableError(
                ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(exception=str(error))
            ) from error

        except socket.gaierror as error:
            raise ElectricityPricesApiClientUnreachableError(
                ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(
                    exception=self._describe_dns_error(error)
                )
            ) from error

        except OSError as error:
            raise ElectricityPricesApiClientUnreachableError(
                ElectricityPricesApiClientCommunicationError.CONNECTION_ERROR.format(
                    exception=self._describe_network_error(error)
                )
            ) from error

    @staticmethod
    def _describe_dns_error(error: socket.gaierror) -> str:
        """Describe DNS resolution errors with IPv4/IPv6 dual stack considerations."""
        error_msg = str(error)

        if "Name or service not known" in error_msg:
            return "DNS resolution failed - domain name not found"
        if "Temporary failure in name resolution" in error_msg:
            return "DNS resolution temporarily failed - network or DNS server issue"
        if "Address family for hostname not supported" in error_msg:
            return "DNS resolution failed - IPv4/IPv6 address family not supported"
        if "No address associated with hostname" in error_msg:
            return "DNS resolution failed - no IPv4/IPv6 addresses found"
        return f"DNS resolution failed - check internet connection: {error_msg}"

    @staticmethod
    def _describe_network_error(error: OSError) -> str:
        """Describe network-level errors with IPv4/IPv6 dual stack considerations."""
        error_msg = str(error)
        errno = getattr(error, "errno", None)

        # Common IPv4/IPv6 dual stack network error codes
        errno_network_unreachable = 101  # ENETUNREACH
        errno_host_unreachable = 113  # EHOSTUNREACH
        errno_connection_refused = 111  # ECONNREFUSED
        errno_connection_timeout = 110  # ETIMEDOUT

        if errno == errno_network_unreachable:
            return "Network unreachable - check internet connection or IPv4/IPv6 routing"
        if errno == errno_host_unreachable:
            return "Host unreachable - routing issue or IPv4/IPv6 connectivity problem"
        if errno == errno_connection_refused:
            return "Connection refused - server not accepting connections"
        if errno == errno_connection_timeout:
            return "Connection timed out - network latency or server overload"
        if "Address family not supported" in error_msg:
            return "Address family not supported - IPv4/IPv6 configuration issue"
        if "Protocol not available" in error_msg:
            return "Protocol not available - IPv4/IPv6 stack configuration issue"
        if "Network is down" in error_msg:
            return "Network interface is down - check network adapter"
        if "Permission denied" in error_msg:
            return "Network permission denied - firewall or security restriction"
        return f"Network error - internet may be down: {error_msg}"

    async def _api_wrapper(
        self,
        data: dict | None = None,
        headers: dict | None = None,
        query_type: ElectricityPricesQueryType = ElectricityPricesQueryType.USER,
    ) -> Any:
        """
        Send one request to the API and return its data.

        Nothing is retried here: the first failure is raised, mapped to the
        exception hierarchy in ``exceptions.py``, and the coordinator tries again
        on its next update.
        """
        headers = headers or prepare_headers(self._access_token, self._user_agent)
        async with self._request_semaphore:
            return await self._make_request(headers, data or {}, query_type)
