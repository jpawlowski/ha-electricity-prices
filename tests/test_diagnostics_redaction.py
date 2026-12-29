"""Diagnostics files get attached to public issues: nothing identifying may be in them."""

from copy import copy
import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.electricity_prices.diagnostics import async_get_config_entry_diagnostics

ADDRESS = "Musterstrasse 1, 12345 Musterstadt"
LOGIN = "login@b.de"
HOME_ID = "96a14971-525a-4420-aae9-e5aedaa129ff"


@pytest.mark.unit
async def test_diagnostics_redact_address_title_and_home_id() -> None:
    """Entry and view titles (built from the address), the home id and personal fields are redacted."""
    coordinator = MagicMock()
    coordinator.home_config.home_id = HOME_ID
    coordinator.home_config.options = {}
    coordinator.data = {
        "home_id": HOME_ID,
        "priceInfo": [],
        "user": {
            "address": {"address1": "Musterstrasse 1", "latitude": 52.5},
            "owner": {"email": "a@b.de"},
            "login": LOGIN,
        },
    }
    coordinator.time_shift.describe.return_value = "none"
    coordinator.time_shift.resolve.return_value = None
    coordinator.time_shift.has_data_coverage.return_value = True
    coordinator.last_exception = RuntimeError(f"Home {HOME_ID} at {ADDRESS} of {LOGIN} has no subscription")
    coordinator.last_successful_update = None
    coordinator.last_user_update = None
    coordinator.lifecycle.last_coordinator_update = None
    coordinator.lifecycle.api_call_date = None

    view_coordinator = copy(coordinator)
    view_coordinator.view = SimpleNamespace(title=f"{ADDRESS} (+1 day)", data={})
    view = SimpleNamespace(coordinator=view_coordinator)
    entry = SimpleNamespace(
        entry_id="entry1",
        version=1,
        minor_version=1,
        domain="electricity_prices",
        title=f"Tibber ({LOGIN})",
        state="loaded",
        data={
            "provider": "tibber",
            "account_id": "account-1",
            "account_name": LOGIN,
            "access_token": "secret-token",
        },
        subentries={
            "home1": SimpleNamespace(title=ADDRESS, data={"home_id": HOME_ID}),
            "sub1": SimpleNamespace(title=f"{ADDRESS} (+1 day)", data={"home_id": HOME_ID}),
        },
        runtime_data=SimpleNamespace(homes={"home1": SimpleNamespace(coordinator=coordinator)}, views={"sub1": view}),
    )

    result = await async_get_config_entry_diagnostics(MagicMock(), entry)  # type: ignore[arg-type]

    dumped = json.dumps(result, default=str)
    for secret in (ADDRESS, "Musterstrasse", HOME_ID, "a@b.de", LOGIN, "account-1", "52.5", "secret-token"):
        assert secret not in dumped, f"{secret!r} leaked into diagnostics"
