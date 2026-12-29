---
name: "Electricity Config Flow"
description: "Which schema and validator module in config_flow_handler/ a field or check belongs in"
applyTo: "custom_components/electricity_prices/config_flow_handler/**"
paths:
  - "custom_components/electricity_prices/config_flow_handler/**"
---

# Electricity Config Flow Instructions

**Procedure:** `haci-config-flow` (plugin `haci-build`). This file adds this integration's own rules to
`haci.config-flow` and `blueprint.config_flow`.

- **A period, rating, volatility or trend option goes into its step's module in `schemas/`** (`periods.py`,
  `price_classification.py`, `price_trend.py`), not into `schemas/options.py`, which holds only the general, display,
  chart data export and reset steps.
- **The best price and peak price steps share one builder** in `schemas/periods.py`: a new period option is a field of
  `_ElectricityPricesPeriodStep`, set in both `_BEST_PRICE` and `_PEAK_PRICE`.
- **A price component goes into `ElectricityPricesFormula` (`logic/price/formula.py`) and `schemas/price_formula.py`.** Amounts
  are entered in the display unit and stored in the base unit of the currency; list them in `AMOUNTS`.
- **A slider comes from `slider()`** in `schemas/selectors.py`.
- **Range checks** go into `validators/periods.py` (period options) or `validators/thresholds.py` (rating, volatility
  and trend thresholds); `validators/credentials.py` only talks to the price source.
- **The setup, reauth and reconfigure steps of a price source come from its class** (`credentials`,
  `setup_placeholders`), never from a step method of its own: [`PROVIDERS.md`](../../docs/development/PROVIDERS.md).
- **A setting of a home is a page of the menu in `home_flow.py`** and is stored in the home's subentry; `options_flow.py`
  holds only what applies to the whole integration. New credentials must belong to the account the entry is connected to.
  Source: docs/development/decisions/20261216-account-entry-home-subentry.md
- Callers import from the `schemas` and `validators` packages, so export a new function in their `__init__.py`.
