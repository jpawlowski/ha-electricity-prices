# Price sources

Every price source, called provider in the code, is one folder in `custom_components/electricity_prices/api/`. Nothing
outside that folder knows which source it talks to. There are Tibber (`api/tibber/`), with an account and finished prices,
Octopus Energy Germany (`api/octopus_germany/`), which works out prices from the rules of a tariff, and Exchange prices
(`api/exchange/`), which asks several [services of exchange prices](#services-of-exchange-prices) that stand in for one
another. `tests/test_example_provider.py` holds the smallest complete one.

## What a folder contains

A folder has one class derived from `ElectricityPricesProvider` (`api/provider.py`). How it splits the rest is its own
business; `api/tibber/` has the HTTP client, the queries and the translation into the neutral types in separate modules.

| Part of the class            | What it says                                                                                                                                           |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `key`                        | Identifies the source in config entries and names its setup steps. Never change it                                                                     |
| `name`, `url`                | Shown in the attribution, on the device page and in messages                                                                                           |
| `credentials`                | The fields of the setup form; empty for a source without login                                                                                         |
| `setup_placeholders`         | Values for the texts of the setup steps, such as a link                                                                                                |
| `home_details`               | Which entries of `HOME_DETAILS` it can fill; the other entities are not created                                                                        |
| `price_basis()`              | What the prices contain in a country, and whether `energy` is the exchange price                                                                       |
| `offers_zones`               | True if its homes are price zones to choose from, not the homes of an account                                                                          |
| `market_timezone`            | With zones: the time zone the server counts its days in, if it is one for all zones                                                                    |
| `states_levels`              | False if its prices have no level; the integration then works it out                                                                                   |
| `data_credit`                | Who the attribution has to name, where a licence asks for more than `name`                                                                             |
| `redact_keys`                | Keys in its own answers that diagnostics and logs must hide                                                                                            |
| `config_from()` and two more | What it takes of the entry's data, whether a credential is missing, and the attribution; only for a source whose entry holds more than its credentials |
| `profile`                    | Whom the source suits, for **Help me choose** in the setup (see below)                                                                                 |
| `async_get_account()`        | Checks the credentials and returns the account with its homes                                                                                          |
| `async_get_prices()`         | Returns the prices of one home for a range                                                                                                             |

The setup form, replacing the credentials, the interval pool, caching, quarter hours and the home's clock come from the shared
code. So does asking only once for a zone that several homes are in (`coordinator/shared_prices.py`): a source with
`offers_zones` is asked for whole days of the zone, and its answer must depend on nothing but the zone and the range. What it leaves out, it has to get elsewhere itself, if there is an elsewhere: nobody asks again for a part of a day.

## Adding a source

1. Copy `api/tibber/` to `api/<key>/` and adapt it, or start from the example in the tests.
2. Add the class to `PROVIDERS` in `api/__init__.py`. With more than one source, the setup asks which one to use.
3. Add the texts to all five files in `translations/`: `config.step.user.menu_options.<key>`, `config.step.<key>`
   (without credentials, it explains the source) and, if it has credentials, `config.step.reauth_<key>` and `config.step.reconfigure_<key>`. Home Assistant reads
   them only from there.
4. State its `profile` and add the texts of the advice, see [Help me choose](#help-me-choose).
5. Add it to [Choose a price source](../user/docs/choose-a-source.md).
6. Test the translation of its answers as `tests/test_tibber_provider.py` does.

A source that needs more than the two requests, or a home detail no other has, changes the shared interface: add the
detail to `HOME_DETAILS` with its entity, rather than a special case for one source outside its folder.

## Services of exchange prices

A new place to get exchange prices from is not a source of its own but a service of `api/exchange/`: it publishes the
result of the same auction as the others, so it can stand in for them.

1. A folder `api/<key>/` with one class derived from `ElectricityPricesExchangeService` (`api/exchange_service.py`):
   `key`, `name`, `data_credit`, `credentials`, `setup_placeholders`, `requires_confirmation`, a `profile` with its
   zones, and `async_get_prices()` for one zone and range.
2. Add it to `SERVICES` in `api/exchange/provider.py`. The setup then offers it as a further choice and slot.
3. Add to all five translations `selector.exchange_service.options.<key>`, the labels of a further slot
   (`config.step.exchange` and `reconfigure_exchange`), and, if it asks for something, the steps `service_<key>`,
   `reconfigure_<key>` and `reauth_<key>`.
4. Add it to [Exchange prices](../user/docs/exchange-prices.md) and give it a page of its own.

A service takes its zones from `api/zones.py`, and `api/exchange_price.py` turns its prices per MWh into intervals in the
currency of the zone. `api/http.py` has the request. Give it a secret in the address as `token`, never in `params`, so
that no error shows it. It handles its own limits (a pause after a refusal, as Nord Pool does) and leaves standing in,
pauses after failures and the check for a day of zeros to the exchange source, which counts days as the auction does, in
Central European Time: [the decision record](decisions/20261229-exchange-prices-one-source.md).

## Help me choose

The setup can recommend a source, and for exchange prices which services to choose (`api/advice.py`). Every source and
service states an `ElectricityPricesSourceProfile` (`api/source_profile.py`); whether it needs an account follows from
`credentials`, and whether a source delivers the whole price from `price_basis()`.

| Field           | What it says                                                                                |
| --------------- | ------------------------------------------------------------------------------------------- |
| `supplier`      | The brand whose customers alone can use it. The setup offers it as an answer                |
| `countries`     | Where that supplier's customers are; None if not limited. Sources with zones leave it out   |
| `zones`         | The bidding zones of a source of exchange prices, from which its countries follow           |
| `has_past_days` | False if it only has days it collected itself                                               |
| `reservations`  | `UNTESTED`, or `TERMS` if the terms of the service forbid this use; that one is never first |

A service is ranked by these, then by its order in `SERVICES`. The first is recommended, with the further ones that need
no account and whose terms allow it behind it. The texts are menu steps of the flow, named after why something is
recommended: `finished_<key>` and `partial_<key>` for a supplier's source; `exchange_<key>`, `fixed_<key>`,
`time_of_day_<key>` and `feed_in_<key>` for exchange prices, where `<key>` is the service to ask first.
`tests/test_source_advisor.py` lists every text that is missing.

## Price forecasts

A forecast source predicts exchange prices and is no price source: it has no account and no homes. It derives from
`ElectricityPricesForecastSource` (`api/forecast.py`) in a folder of its own, `api/epex_predictor/` so far, names the
zones it covers and returns intervals per kWh in the currency of the zone. `FORECAST_SOURCE` in `api/__init__.py` is
the one in use; a second one needs a choice in the settings of a home. `coordinator/price_forecast.py` works out what a
household pays and keeps it apart: [the decision record](decisions/20261229-price-forecast-apart.md).

## Rules for the two requests

- They raise the exceptions of `api/exceptions.py` and nothing else. Only rejected credentials raise
  `ElectricityPricesApiClientAuthenticationError`, which makes Home Assistant ask for new ones.
- They do not retry; the coordinator's next update is the retry.
- Prices are in the main unit of the currency per kWh (EUR, not cent), and every time is aware.
- An interval has the length the source has it in. The pool splits hours into quarter hours.
- `level` stays `None` where the source has none, and `states_levels` is then False. The integration works the level out
  from the price to pay (`logic/price/level.py`) and keeps the days that needs in the interval pool.
- A price that may lack a part is worse than none: the pool would keep it. Raise the error for an outage instead.
- `price_basis()` decides what users are asked for. Compare it with real prices, and set `confirmed=False` where you could
  not. Why it differs by country: [the decision record](decisions/20261229-price-components.md).
- Where `total` is the bare exchange price, `energy` holds the same.
- `now` is always the real clock, also under a time-travel view.
- The folder imports neither Home Assistant nor anything outside `api/`; `script/architecture-check` enforces it.
