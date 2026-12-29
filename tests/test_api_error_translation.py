"""Test that API failures reach the user as translated Home Assistant errors."""

from datetime import timedelta
import logging
from unittest.mock import Mock

import pytest

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientUnreachableError,
)
from custom_components.electricity_prices.const import DOMAIN
from custom_components.electricity_prices.coordinator.price_data_manager import ElectricityPricesPriceDataManager
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import UpdateFailed, UpdateFailedUnreachable

_LOG = ElectricityPricesLogAdapter(logging.getLogger(__name__), "[Test]")


def _manager() -> ElectricityPricesPriceDataManager:
    provider = Mock()
    provider.name = "Tibber"
    return ElectricityPricesPriceDataManager(
        provider_name="Tibber",
        provider=provider,
        store=Mock(),
        log=_LOG,
        user_update_interval=timedelta(days=1),
        time=Mock(),
        home_id="home-123",
        interval_pool=Mock(),
    )


@pytest.mark.unit
async def test_authentication_error_raises_translated_auth_failed() -> None:
    """A rejected token starts reauth with a translated message."""
    with pytest.raises(ConfigEntryAuthFailed) as raised:
        await _manager().handle_api_error(ElectricityPricesApiClientAuthenticationError("bad token"))

    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "invalid_access_token"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(ElectricityPricesApiClientCommunicationError("bad gateway"), UpdateFailed, id="communication"),
        pytest.param(ElectricityPricesApiClientPermissionError("forbidden"), UpdateFailed, id="permission"),
        pytest.param(ElectricityPricesApiClientError("Unknown GraphQL error"), UpdateFailed, id="generic"),
        pytest.param(ElectricityPricesApiClientUnreachableError("timeout"), UpdateFailedUnreachable, id="unreachable"),
    ],
)
async def test_other_errors_raise_translated_update_failed(
    error: ElectricityPricesApiClientError, expected: type[UpdateFailed]
) -> None:
    """Every other API error retries with a translated message; an unreachable Tibber is logged at info, not error."""
    with pytest.raises(UpdateFailed) as raised:
        await _manager().handle_api_error(error)

    assert type(raised.value) is expected
    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "api_request_failed"
    assert raised.value.translation_placeholders == {"error": str(error), "provider": "Tibber"}
