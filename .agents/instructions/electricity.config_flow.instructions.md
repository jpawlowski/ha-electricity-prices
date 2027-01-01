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
- **A new kind of price component goes into `ElectricityPricesComponentKind` (`logic/price/components.py`)**, and its label into
  `selector.price_component_kind`. Amounts are entered, shown and stored in the base unit of the currency, never in the display unit; a kind with a
  percentage goes into `PERCENT_KINDS`.
- **An amount gets into `logic/price/official_fees.py` only if an official source was opened for it and practically every
  household of the country or zone pays it**; otherwise the fee stays without one and is for the user to enter. Append a
  new amount, never change an old one: it prices the past. Then run `python3 script/docs/generate-official-amounts.py`.
  Every December, and before each release, go through the amounts whose `end` is near.
  Source: docs/development/decisions/20270101-price-components-by-owner.md
- **What a household pays is stored in three lists by what makes it change** (`AREA_KEYS` in `utils/price_settings.py`),
  and the price model is built only by `price_model_of()`. Automatic taxes are never stored, and nothing may change a saved
  list but the user.
  Source: docs/development/decisions/20270101-price-components-by-owner.md
- **Options of a select inside of an `ObjectSelector` need their labels from the backend** (`async_get_translations`): the
  frontend translates neither them nor the values in the list.
- **A slider comes from `slider()`** in `schemas/selectors.py`.
- **Range checks** go into `validators/periods.py` (period options) or `validators/thresholds.py` (rating, volatility
  and trend thresholds); `validators/credentials.py` only talks to the price source.
- **The setup, reauth and reconfigure steps of a price source come from its class** (`credentials`,
  `setup_placeholders`), never from a step method of its own: [`PROVIDERS.md`](../../docs/development/PROVIDERS.md).
- **The setup of exchange prices asks for the zone before the services** and offers only those that have it; there is no
  questionnaire in front of the sources. Source: docs/development/decisions/20261229-setup-without-advisor.md
- **A setting of a home is a page of the menu in `home_flow.py`** and is stored in the home's subentry; `options_flow.py`
  holds only what applies to the whole integration. New credentials must belong to the account the entry is connected to.
  Source: docs/development/decisions/20261216-account-entry-home-subentry.md
- **Every flow that creates a home asks for fees and taxes through `config_flow_handler/fees.py`** where the source's
  `price_basis` includes nothing; `component_pages.py` builds the pages with price components for the setup and the menu.
- Callers import from the `schemas` and `validators` packages, so export a new function in their `__init__.py`.
- **A home changes its price source through `config_flow_handler/source_change.py`**, and `utils/registry_move.py`
  moves its devices and registry entries; whatever else belongs to a home or a view has to move there too.
  Source: docs/development/decisions/20261230-replace-home-by-moving-beside-it.md
- **A home that replaces a set-up one moves beside it**, under a new key; the other is removed only after the new source
  has set up the moved one. Nothing of it may be removed earlier, and nothing the user did not confirm.
  Source: docs/development/decisions/20261230-replace-home-by-moving-beside-it.md
- **A move holds both accounts while it runs** (`is_moving()`), and taking one back never removes a subentry that still
  has registry entries, nor moves a device while an entity of it could not go back.
  Source: docs/development/decisions/20261230-replace-home-by-moving-beside-it.md
- **A step both the setup and a home's dialog show is a mixin** (`credential_steps.py`, `exchange_flow.py`, `fees.py`);
  its texts stand under `config` and `config_subentries.home` alike, which `tests/test_translation_placeholders.py` checks.
- **`home_id` is not unique: several homes can be in one price zone.** Whatever must differ between homes (unique IDs,
  device identifiers, the link of a view) comes from `home_config.key`; a home is added with `new_home_key()`.
  Source: docs/development/decisions/20261229-several-homes-per-price-zone.md
- **A setup of `tibber_prices` is taken over in `utils/takeover/`, by the setup of the account's entry, never by the flow
  itself.** Renaming a setting, an entity key or an attribute that 1.1.0 has needs a translation there, or a line in its
  list of what users have to change. No aliases for actions, cards or blueprints of the old domain.
  Source: docs/development/decisions/20261229-take-over-tibber-prices.md
- **What belongs to a home (its time-travel views and its battery) comes from `attached_to_home()`**
  (`utils/battery_config.py`): it moves, is replaced and is removed with its home.
  Source: docs/development/decisions/20261230-battery-own-subentry.md
- **Which home the Energy dashboard describes is a setting of the home** (`CONF_ENERGY_DASHBOARD`): read it with
  `uses_energy_dashboard()` (`utils/home_config.py`), never from a battery or an action's own setting.
  Source: docs/development/decisions/20261230-battery-own-subentry.md
- **Text a flow puts into a dialog itself (placeholders, labels of options, numbers, dates) uses `self._language`**
  (`language.py`), the language of the person who sees it. `hass.config.language` is only for what is stored, such as
  titles. Load the translations of the one you use.
