---
comments: false
---

# Removing the integration

Removing the integration takes three steps: delete the entry of your price source, clean up what still refers to the integration, then delete the integration's files.

:::tip Only want to pause it?
Disable the account instead: in its ⋮ menu, select **Disable**. The integration then stops fetching and drops the prices it stored, and fetches fresh ones when you enable it again.
:::

## Delete the account

If you have several entries, such as two accounts, repeat these steps for each:

1. Go to **Settings** > **Devices & services** and select **Electricity Prices & Planning**.
2. Next to the account, open the ⋮ menu and select **Delete**.
3. Confirm.

Deleting the account also removes, for every home in it:

- The home's device and all its entities.
- The home's [time-travel views](time-travel.md), with their devices and entities.
- The repair issues about the home, such as missing tomorrow prices, rate limiting or an outage of the price source.
- The price data the integration stored for the home and for each of its views.
- With the last account, the [recorded appliance runs](appliance-runs-actions.md).

With the last account, what the integration remembered for your automations is removed too.

To remove only one home, open the ⋮ menu next to that home and select **Delete**. The rest of the account stays.

## Clean up what refers to the integration

Home Assistant does not change your own configuration when you delete the integration. Check these places yourself:

- **Dashboards.** The integration loads its [dashboard cards](dashboard-cards.md) into Home Assistant on its own, so there is no dashboard resource to remove. After the integration is gone and Home Assistant has restarted, a card of this integration that is still on a dashboard shows an error. Remove those cards, and any other cards or views that show the integration's entities, such as ones you built from the [dashboard examples](dashboard-examples.md) or [chart examples](chart-examples.md).
- **Automations, scripts and templates.** Anything that uses the integration's entities or calls one of its `electricity_prices.*` [actions](actions.md) stops working. Edit or delete them under **Settings** > **Automations & scenes**, and remove template sensors that read from them.
- **`configuration.yaml`.** Delete the `custom_components.electricity_prices` lines under `logger:` if you added them for [debug logging](troubleshooting.md#debug-logging).

Restart Home Assistant after editing `configuration.yaml`.

## Delete the integration's files

Remove the files the same way you [installed](installation.md) them:

- **Marketplace:** Go to **Settings** > **Marketplace**, open **Electricity Prices & Planning** and remove it from there.
- **Manual installation:** Delete the folder `custom_components/electricity_prices` from your Home Assistant configuration directory.

Then restart Home Assistant.
