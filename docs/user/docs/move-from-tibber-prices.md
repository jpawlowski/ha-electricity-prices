---
sidebar_label: 🚚 Move from Tibber Prices
---

# Moving from Tibber Prices

If you use the integration **Tibber Prices & Planning** (`tibber_prices`), the setup can take over your homes. Your entities keep their IDs and their history.

## Before you start

- **Update Tibber Prices & Planning to version 1.1.0 or newer** and restart Home Assistant. A disabled home has to be enabled once after the update.
- **Do not delete Tibber Prices & Planning first.** The setup reads your homes from it. What is deleted before the move cannot come along.
- **Do not set up the same Tibber home here beforehand.** If you already did, remove it here first.
- **Make a [backup](https://www.home-assistant.io/common-tasks/general/#backups).** After a successful move, there is no button to go back.

## Move your homes

1. Go to **Settings → Devices & Services** and select **+ Add Integration**
2. Search for **Electricity Prices & Planning**
3. Select **Move from Tibber Prices**. It only appears while Tibber Prices & Planning has homes to move
4. With several Tibber accounts, choose one. All its homes move together
5. Read what moves and what you have to change yourself, then select **Continue**
6. Select **Move now** and wait for the result

If Tibber no longer accepts your token, the setup asks for a new one. If something goes wrong during the move, everything goes back and Tibber Prices & Planning keeps running as before. If you close the window, the move goes on, and the list waits under **Settings → System → Repairs**.

## What comes along

| | Comes along |
|---|---|
| Homes and [time-travel views](time-travel.md) | Yes. A home that was disabled runs after the move |
| Settings of each home | Yes |
| Entities | Yes, with ID, name, icon, area, labels, and whether they are disabled or hidden |
| History and statistics | Yes |
| [Runtime overrides](config-runtime-overrides.md) | Yes, with their values |
| Devices | Yes, with name, area and labels |
| Choice of [appliance blueprints](automation-examples.md) | Yes. Your automations still use the old blueprint until you change them |
| Stored prices | No, they are fetched again |
| `chart_export` in `configuration.yaml` | No. Use the [chart actions](chart-actions.md) |

Automations and dashboards that use an entity or a device keep working.

## What you have to change

The setup searches your automations, scripts, dashboards and the helpers you made in the user interface. It lists each place with the replacement: before the move, at the end, and under **Settings → System → Repairs** until you confirm the notice.

| In Tibber Prices & Planning | Here |
|---|---|
| Actions `tibber_prices.*` | `electricity_prices.*`, with the same names. `plan_charging` counts losses, see [Values that are different](#values-that-are-different) |
| `entry_id` or `view_id` in an action | `device_id`, the device of the home or view |
| `entry_id` in `refresh_user_data` | `entry_id` of the Tibber account |
| Cards `custom:tibber-prices-*` | `custom:electricity-prices-*` |
| Colors `--tibber-prices-*-color` | `--electricity-prices-*-color` |
| Blueprints in `tibber_prices/` | Blueprints in `electricity_prices/` |
| Blueprint input `entry_id` (appliances) | `home_device` |
| Text helper under **Memory** (appliance blueprints) | None. The integration remembers; delete the helper |
| Blueprint input `price_sensor` (heat pump) | `level_sensor`, a price level sensor |
| Event `tibber_prices_data_updated` | `electricity_prices_data_updated` |
| `integration_entities('tibber_prices')` | `integration_entities('electricity_prices')` |

### Values that are different

| Entity or action | Before | Here |
|---|---|---|
| Price ratings | Attributes `level_id`, `level_value` | `rating_id`, `rating_value` |
| Remaining time, starts in, duration of periods and price phases | Attributes ending in `_minutes` held seconds, in version 1.1 | They hold minutes |
| **Best Price Starts In** (`best_price_next_in_minutes`), **Peak Price Starts In** (`peak_price_next_in_minutes`) | 0 without a further period, in version 1.1 | Unknown |
| Action `plan_charging` without an efficiency value | No losses | 0.75 for charging and discharging together: about 15 % more from the grid for the same charge level. For a car set `charging_efficiency: 0.93`. A later discharge pays only if the price you buy at is below 75 % of the price then. |

### Cards and tools of others

- **Cards that only read an entity keep working.** The entity keeps its ID.
- **Cards and tools that talk to `tibber_prices` directly no longer get data from it after the move**, until they support this integration. An example is the [Wattrio Energy Graph](https://github.com/spikesch/wattrio-energy-graph), which calls the actions `tibber_prices.get_chartdata` and `tibber_prices.get_price` with an `entry_id`.

The list only names such a card if `tibber_prices` stands in its settings. A card that finds the integration on its own, or has nothing but the `entry_id` in its settings, is not listed.

### What the setup cannot search

Look for `tibber_prices` and `tibber-prices` yourself in:

- Dashboards written in YAML
- Templates in `configuration.yaml` and packages
- Themes
- Automations and scripts that are disabled as an entity. The list names them

## After the move

In Tibber Prices & Planning, the homes that moved are switched off, but not deleted.

1. Change what the list names.
2. **Restart Home Assistant before you delete anything.** Once everything is in its place, a notice under **Settings → System → Repairs** offers to delete the old homes.
3. Confirm that notice.
4. **Only when no home is left in Tibber Prices & Planning**, remove it in the Marketplace. With a second Tibber account that has not moved yet, keep it.

:::caution Do not enable the old homes again
Tibber Prices & Planning would create its entities a second time, under new IDs. The ones you moved stay as they are.
:::

## If the move does not start or does not work

| Message | What to do |
|---|---|
| Update to version 1.1.0 | Update Tibber Prices & Planning and restart Home Assistant |
| The home is set up here already | Remove the home here, or delete it in Tibber Prices & Planning |
| Your Tibber account is disabled | Enable it in Electricity Prices & Planning |
| Tibber cannot be reached | Check your internet connection and try again in a few minutes |
| The move did not work, and nothing has changed | Read the reason under **Settings → System → Logs**, restart Home Assistant and try again |
| The move is not finished yet | Restart Home Assistant. The move continues on its own |
