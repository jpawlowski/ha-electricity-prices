"""The appliance blueprints know the subunit of every currency the integration shows."""

from pathlib import Path
import re

import pytest

import custom_components.electricity_prices as integration
from custom_components.electricity_prices.const import CURRENCY_INFO

BLUEPRINTS = Path(integration.__file__).parent / "blueprints" / "automation" / "electricity_prices"


@pytest.mark.unit
@pytest.mark.parametrize("path", sorted(BLUEPRINTS.glob("appliance_*.yaml")), ids=lambda path: path.stem)
def test_every_subunit_counts_in_hundredths(path: Path) -> None:
    """An unknown one would be read as the main unit, which makes the minimum savings a hundred times too small."""
    text = path.read_text(encoding="utf-8")
    minor_units = re.search(r"minor_units: \[(.*)\]", text)
    assert minor_units is not None

    for major, minor, _ in CURRENCY_INFO.values():
        assert f"'{minor}'" in minor_units.group(1)
        assert f"'{minor}': ('{major}', 100)" in text
