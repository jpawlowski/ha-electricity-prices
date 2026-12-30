# Configuration

:::tip Entity ID tip
`<home_name>` is a placeholder for your home's display name in Home Assistant. Entity IDs are derived from the displayed name (localized), so the exact slug may differ. **Can't find a sensor?** Use the **[Entity Reference (All Languages)](sensor-reference.md)** to search by name in your language.
:::

## Initial Setup

After [installing](installation.md) the integration:

1. Go to **Settings → Devices & Services**
2. Click **+ Add Integration**
3. Search for **Electricity Prices & Planning**
4. **Select where the prices come from** and follow its steps:

| Source | What you enter | Details |
|--------|----------------|---------|
| Tibber | An access token, then your homes | [Tibber](tibber.md) |
| Octopus Energy Germany | The login of the Octopus app, then your meter points | [Octopus Energy Germany](octopus-germany.md#setup) |
| Exchange prices | Your price zone and the services to ask, then your fees | [Exchange prices](exchange-prices.md#setup) |

Each home gets its own device with its own sensors. Data typically arrives within 1–2 minutes.

### Adding Another Home

You connect an account once. To add another home of the same account later:

1. Go to **Settings → Devices & Services → Electricity Prices & Planning**
2. Select **Add home**
3. Select the home and confirm

For a home that belongs to a different account, select **Add service** on the same page and sign in to that account.

With exchange prices there is no account: **Add home** offers every price zone, also one that a home is in already. See [Several homes in one zone](exchange-prices.md#several-homes-in-one-zone).

### Replacing the Token or Password

Open the **⋮** menu of the account and select **Reconfigure**. The new token or password has to belong to the same account. If your source no longer accepts the old one, Home Assistant asks you for a new one by itself. Your homes, entities and settings stay as they are.

## Changing the Price Source of a Home

A home can move to another price source, for example when you change your supplier or want to be independent of it. Changing the [services of exchange prices](exchange-prices.md#setup) is no such move: select **Reconfigure** on the entry, and nothing about your homes changes. Its settings, price components, entity IDs, names, areas and history stay, and so do its [time-travel views](time-travel.md). Automations and dashboards keep working with it, with two exceptions: an action that names the account with `entry_id` needs the new one, and entities the new source has no data for are unavailable. As long as the old account stays set up, `electricity_prices.refresh_user_data` needs `entry_id`, which it can do without while there is only one account.

1. Open the settings of the home that shall move and choose **🔁 Change Price Source**
2. Say where to: an account you have set up, or a price source to sign in to. **Tibber, another account** also moves a home between two Tibber accounts
3. For a new account, sign in as in the setup. For [exchange prices](exchange-prices.md) without an entry, choose the price zone and the services
4. Choose the home of the account; with only one, this page is skipped. A price zone that a home is in already can be chosen too, and so can a home that is [set up there already](#replace-a-home-that-is-set-up-already)
5. Read what changes, then select **Change price source**
6. When you move to exchange prices and no fees and taxes are entered, say whether to enter them now or later, or to use the bare price

The home moves after the last of these pages. Closing the window before changes and saves nothing; a new account gets its entry only then, and loses it again if the move fails. Closing it while the home moves does not stop the move; a failed one then appears under **Settings → Repairs**.

Opening the page of an account that is set up asks it for its homes, so a new one is offered; open it again after a few minutes if you have just added one there. Where it does not answer, the page shows what was last known and says so.

If Home Assistant restarts in the middle of a change, it finishes it at the next start. A change that [replaces a home](#replace-a-home-that-is-set-up-already) is the exception: until the new source has delivered prices, the restart takes it back, so repeat it.

While a home moves, no other home can move from or to the two accounts. Adding a time-travel view to one of the homes meanwhile stops the move, and nothing you did not confirm is removed.

If you remove the home that is moving while it moves, the move stops: that home is gone, and the one at the new source stays as it is.

The last page tells you what to check:

- **Entities without data.** Not every source knows everything about a home. These entities stay with their history, but are unavailable. They work again if you move back.
- **[Price components](price-components.md).** One source delivers the finished price, another only the exchange price. Compare the components with your bill.
- **Exchange price.** Not every source tells it. Without it, percentages of it and markups no longer count, and a [feed-in price](feed-in-price.md) without a fixed payment has no value.
- **Currency.** Amounts you entered keep their numbers, so enter them again in the new currency.

An old account that is left without a home stays set up; delete it if you no longer need it.

### Replace a Home That Is Set Up Already

You may have set up your home when you added the new source. Choose it all the same: the home that moves takes over its prices and keeps its own entities, IDs, names, areas, settings, views and history. The other one is removed with its time-travel views, device and entities, and **their history and settings are deleted for good**. Automations and dashboards that use its entities stop working.

The last page says how many entities and views that are, and names the automations, scripts and scenes that use them; dashboards are not searched. Tick the box to go on.

Nothing of the other home is removed before the new source has delivered prices for the home that moves. If that fails, or Home Assistant restarts before, both homes are as they were.

## Settings of a Home

Every home has its own settings. Open them at:

**Settings → Devices & Services → Electricity Prices**, then the gear icon next to your home

The gear icon next to the account is for something else: there you select the [appliance blueprints](automation-examples.md), which apply to all homes.

A menu appears with all configuration sections. Pick any section, adjust settings, then return to the menu — there is no required order. All sections have sensible defaults and can be revisited independently at any time.

```mermaid
graph LR
    Menu["⚙️ Settings of the home"]
    Menu --> GS["⚙️ General Settings"]
    Menu --> DS["💱 Currency Display"]
    Menu --> PC["🧾 Price Components"]
    Menu --> FI["☀️ Feed-In Price"]
    Menu --> PF["🔮 Price Forecast"]
    Menu --> PR["📊 Price Rating"]
    Menu --> PL["🏷️ Price Level"]
    Menu --> VO["💨 Price Volatility"]
    Menu --> BP["💚 Best Price Period"]
    Menu --> PP["🔴 Peak Price Period"]
    Menu --> PT["📈 Price Trend"]
    Menu --> CD["📊 Chart Data Export"]
    Menu --> CS["🔁 Change Price Source"]
    Menu --> RD["🔄 Reset to Defaults"]

    style Menu fill:#e6f7ff,stroke:#00b9e7,stroke-width:2px
    style BP fill:#e6fff5,stroke:#00c853,stroke-width:2px
    style PP fill:#fff0f0,stroke:#ff5252,stroke-width:2px
```

| Section | What you configure |
|---------|-------------------|
| [⚙️ General Settings](config-general.md) | Extended descriptions, average sensor display mode (Median / Mean) |
| [💱 Currency Display](config-currency.md) | Base currency vs. subunit display, price precision |
| [🧾 Price Components](price-components.md) | What you pay that your price source does not include: grid fee, taxes, margin, VAT |
| [☀️ Feed-In Price](feed-in-price.md) | What you get for feeding into the grid, for example from solar panels |
| [🔮 Price Forecast](price-forecast.md) | Predicted prices for the days after tomorrow, off unless you turn it on |
| [📊 Price Rating](config-price-rating.md) | LOW / HIGH thresholds, hysteresis, gap tolerance |
| [🏷️ Price Level](config-price-level.md) | Gap tolerance for the price levels |
| [💨 Price Volatility](config-volatility.md) | CV thresholds for Moderate / High / Very High volatility |
| [💚 Best Price Period](config-best-price.md) | Cheap window detection: flex, distance, relaxation, runtime overrides |
| [🔴 Peak Price Period](config-peak-price.md) | Expensive window detection: same settings, opposite direction |
| [📈 Price Trend](config-price-trend.md) | Rising / Falling thresholds for trend sensors |
| [📊 Chart Data Export](config-chart-export.md) | Chart export sensor for cards that read attributes (otherwise use [Chart Actions](chart-actions.md)) |

Advanced: [🔁 Runtime Override Entities](config-runtime-overrides.md) — number and switch entities for automating configuration changes at runtime.
