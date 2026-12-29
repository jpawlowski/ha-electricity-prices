"""What a household pays, worked out from the exchange price."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.logic.price.formula import (
    ElectricityPricesDailyWindow,
    ElectricityPricesFormula,
    parse_windows,
    windows_overlap,
)

BERLIN = ZoneInfo("Europe/Berlin")
MODULE_3 = {
    "surcharge": 0.05,
    "grid_fee": 0.10,
    "low_grid_fee": 0.02,
    "low_windows": ["23:00-05:00"],
    "high_grid_fee": 0.16,
    "high_windows": ["11:00-13:00", "17:00-20:00"],
    "quarters": ["1", "4"],
    "vat_percent": 19,
}


@pytest.mark.unit
def test_nothing_entered_leaves_the_exchange_price() -> None:
    """There are no surcharges the user did not enter."""
    assert ElectricityPricesFormula.from_options({}).total(0.08825, datetime(2026, 12, 29, tzinfo=BERLIN)) == 0.08825


@pytest.mark.unit
@pytest.mark.parametrize(
    ("spot", "expected"),
    [pytest.param(0.10, 0.36295, id="positive"), pytest.param(-0.10, 0.11305, id="negative")],
)
def test_components_add_up_and_vat_comes_last(spot: float, expected: float) -> None:
    """(0.10 * 1.05 + 0.15 + 0.05) * 1.19, and the same markup in percent on a negative price."""
    formula = ElectricityPricesFormula(markup_percent=5, surcharge=0.15, grid_fee=0.05, vat_percent=19)

    assert formula.total(spot, datetime(2026, 12, 29, tzinfo=BERLIN)) == pytest.approx(expected)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("moment", "fee"),
    [
        pytest.param(datetime(2026, 12, 29, 10, 45), 0.10, id="before-high"),
        pytest.param(datetime(2026, 12, 29, 11, 0), 0.16, id="high-starts"),
        pytest.param(datetime(2026, 12, 29, 12, 59), 0.16, id="within-a-quarter-hour"),
        pytest.param(datetime(2026, 12, 29, 13, 0), 0.10, id="high-ended"),
        pytest.param(datetime(2026, 12, 29, 19, 45), 0.16, id="second-high-window"),
        pytest.param(datetime(2026, 12, 29, 23, 0), 0.02, id="low-before-midnight"),
        pytest.param(datetime(2026, 12, 29, 4, 45), 0.02, id="low-after-midnight"),
        pytest.param(datetime(2026, 12, 29, 5, 0), 0.10, id="low-ended"),
        pytest.param(datetime(2026, 6, 29, 11, 0), 0.10, id="quarter-without-windows"),
        pytest.param(datetime(2026, 3, 31, 23, 45), 0.02, id="last-interval-of-the-quarter"),
        pytest.param(datetime(2026, 4, 1, 0, 0), 0.10, id="first-interval-of-the-next"),
    ],
)
def test_the_grid_fee_follows_windows_and_quarters(moment: datetime, fee: float) -> None:
    """Outside of the windows, and in quarters without them, the normal fee applies."""
    formula = ElectricityPricesFormula.from_options(MODULE_3)

    assert formula.grid_fee_at(moment.replace(tzinfo=BERLIN)) == fee


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "stored"),
    [("17:00-20:00", "17:00-20:00"), (" 7:15 – 9:00 ", "07:15-09:00"), ("22:00-24:00", "22:00-24:00")],
)
def test_a_window_is_read_leniently_and_stored_in_one_form(text: str, stored: str) -> None:
    """Spaces, a dash and a missing zero are no mistake."""
    assert str(ElectricityPricesDailyWindow.parse(text)) == stored


@pytest.mark.unit
@pytest.mark.parametrize(
    "text", ["", "17:00", "17-20", "17:00-17:00", "17:10-20:00", "17:00-25:00", "24:00-02:00", "a-b"]
)
def test_what_is_no_window_is_refused(text: str) -> None:
    """Also what would cut a quarter hour in two."""
    with pytest.raises(ValueError, match=r"."):
        ElectricityPricesDailyWindow.parse(text)


@pytest.mark.unit
def test_overlapping_windows_are_found_across_midnight() -> None:
    """Touching is fine, sharing a quarter hour is not."""
    night = parse_windows(["22:00-06:00"])

    assert not windows_overlap(night, parse_windows(["06:00-08:00", "20:00-22:00"]))
    assert windows_overlap(night, parse_windows(["05:45-08:00"]))
