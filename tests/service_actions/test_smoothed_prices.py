"""Smoothing helps to find a window, but the prices reported have to be the real ones."""

import pytest

from custom_components.electricity_prices.service_actions.helpers import (
    restore_original_prices,
    smooth_service_intervals,
)


@pytest.mark.unit
def test_a_smoothed_price_is_restored(prices_2026_12_06: list[dict]) -> None:
    smoothed = smooth_service_intervals(prices_2026_12_06)

    assert smoothed != prices_2026_12_06
    assert restore_original_prices(smoothed) == prices_2026_12_06
