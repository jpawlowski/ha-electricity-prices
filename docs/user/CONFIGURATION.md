# Configuration Reference

Everything is configured under **Settings** → **Devices & Services** → **Electricity Prices & Planning**.

## Connecting Tibber

| Field        | Description                                                                                                       |
| ------------ | ----------------------------------------------------------------------------------------------------------------- |
| Access token | A personal token from [Tibber's developer page](https://developer.tibber.com/settings/access-token)               |
| Homes        | The homes to set up. Homes without a current or upcoming contract are not listed. Each one becomes its own device |

An account is set up once. To add a home later, select **Add home** on the entry; to remove one, delete it there.

## Settings of a home

Open the menu of the home on the entry and select **Change settings**.

| Field      | Description                                                                                              |
| ---------- | -------------------------------------------------------------------------------------------------------- |
| Price unit | Hundredths (ct, øre) or the base currency unit (€, kr). Without a choice, euro prices are shown in cents |

After a change, adjust automations and dashboards that compare prices with a fixed number. Home Assistant asks what to
do with the old statistics: delete them, because they are in the old unit.

## Replacing the access token

Open the **3 dots menu** of the entry and select **Reconfigure**. The new token has to belong to the same Tibber account.

## When prices are fetched

The integration fetches prices when some are missing: at startup, and from about 13:00 Central European Time on, when
the prices of the next day are published. The interval cannot be configured. If Tibber does not answer, the known prices
stay in use for as long as they cover the current time, also after a restart of Home Assistant.

## Diagnostics

Open the **3 dots menu** of the entry and select **Download diagnostics**. The file contains the prices; the access
token, the account and the home are left out.

## Related Documentation

- [Getting Started](./GETTING_STARTED.md)
- [Examples](./EXAMPLES.md)
