"""Every list of homes and price zones is shown in the order of the names, which the frontend does."""

import probatio
import pytest

from custom_components.electricity_prices.config_flow_handler.schemas import (
    get_home_schema,
    get_homes_schema,
    get_source_home_schema,
)

OPTIONS = [{"value": "BG", "label": "Bulgaria"}, {"value": "CH", "label": "Switzerland"}]


@pytest.mark.unit
@pytest.mark.parametrize(
    "schema",
    [
        pytest.param(get_homes_schema(OPTIONS), id="setup"),
        pytest.param(get_home_schema(OPTIONS), id="add-home-and-views"),
        pytest.param(get_source_home_schema(OPTIONS), id="move"),
    ],
)
def test_homes_are_sorted_by_name(schema: probatio.Schema) -> None:
    [selector] = schema.schema.values()

    assert selector.config["sort"] is True
