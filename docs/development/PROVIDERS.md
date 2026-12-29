# Price sources

Every price source, called provider in the code, is one folder in `custom_components/electricity_prices/api/`. Nothing
outside that folder knows which source it talks to. `tests/test_example_provider.py` holds the smallest complete one.

## What a folder contains

A folder has one class derived from `ElectricityPricesProvider` (`api/provider.py`). How it splits the rest is its own
business; `api/tibber/` has the HTTP client, the queries and the translation into the neutral types in separate modules.

| Part of the class     | What it says                                                                       |
| --------------------- | ---------------------------------------------------------------------------------- |
| `key`                 | Identifies the source in config entries and names its setup steps. Never change it |
| `name`, `url`         | Shown in the attribution, on the device page and in messages                       |
| `credentials`         | The fields of the setup form; empty for a source without login                     |
| `setup_placeholders`  | Values for the texts of the setup steps, such as a link                            |
| `home_details`        | Which entries of `HOME_DETAILS` it can fill; the other entities are not created    |
| `redact_keys`         | Keys in its own answers that diagnostics and logs must hide                        |
| `async_get_account()` | Checks the credentials and returns the account with its homes                      |
| `async_get_prices()`  | Returns the prices of one home for a range                                         |

The setup form, replacing the credentials, the interval pool, caching, quarter hours and the home's clock come from the shared
code.

## Adding a source

1. Copy `api/tibber/` to `api/<key>/` and adapt it, or start from the example in the tests.
2. Add the class to `PROVIDERS` in `api/__init__.py`. With more than one source, the setup asks which one to use.
3. Add the texts to all five files in `translations/`: `config.step.provider.menu_options.<key>`, `config.step.<key>`
   and, if it has credentials, `config.step.reauth_<key>` and `config.step.reconfigure_<key>`. Home Assistant reads
   them only from there.
4. Test the translation of its answers as `tests/test_tibber_provider.py` does.

A source that needs more than the two requests, or a home detail no other has, changes the shared interface: add the
detail to `HOME_DETAILS` with its entity, rather than a special case for one source outside its folder.

## Rules for the two requests

- They raise the exceptions of `api/exceptions.py` and nothing else. Only rejected credentials raise
  `ElectricityPricesApiClientAuthenticationError`, which makes Home Assistant ask for new ones.
- They do not retry; the coordinator's next update is the retry.
- Prices are in the main unit of the currency per kWh (EUR, not cent), and every time is aware.
- An interval has the length the source has it in. The pool splits hours into quarter hours.
- `level` stays `None` where the source has none. Nothing calculates one yet: the price level entities of such a source
  have no value, and the period calculation reads a missing level as `NORMAL`. The default level filters (`cheap`,
  `expensive`) then match nothing, so best and peak price periods appear only through relaxation. Solve this before the
  first source without levels ships.
- `now` is always the real clock, also under a time-travel view.
- The folder imports neither Home Assistant nor anything outside `api/`; `script/architecture-check` enforces it.
