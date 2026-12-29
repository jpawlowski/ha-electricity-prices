---
comments: false
---

# Community Examples

This page collects **real-world examples** contributed by the community — templates, automations, dashboard cards, and creative solutions built with Electricity Prices.

> **Before you start:** All examples require adaptation to your setup. At minimum, replace entity IDs like `sensor.<home_name>_...` with your own. See **Settings → Devices & Services → Entities** to find the correct IDs.

---

## Feed-in and price components

Earlier versions of this page showed how to calculate the feed-in price, grid fees and taxes with helpers and template sensors, among them an example for the Netherlands by OdynBrouwer. You do not need them any more: enter what your contract says under [Feed-In Price](feed-in-price.md) and [Price Components](price-components.md), and every sensor, period and action works with it. Entries can have a first and a last day, so new rates on January 1 take effect by themselves.

### Store solar power or feed it in

**Price Difference to Feed-In** says what a kilowatt hour from the grid costs more than a fed-in one brings. While it is above zero, it is worth more to use your solar power yourself.

<details>
<summary>Show YAML: Battery charging by the price difference</summary>

```yaml
automation:
  - alias: "Battery: store solar power while it is worth more at home"
    triggers:
      - trigger: state
        entity_id: sensor.<home_name>_price_difference_to_feed_in
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.state | is_number }}"
    actions:
      - action: "switch.turn_{{ 'on' if trigger.to_state.state | float > 0 else 'off' }}"
        target:
          entity_id: switch.battery_charging
```

</details>

---

## Contributing Your Own Examples

Have a useful template, automation, or dashboard card built with Electricity Prices? We'd love to feature it here!

1. Share it in a [GitHub Discussion](https://github.com/jpawlowski/ha-electricity-prices/discussions)
2. Describe your use case and include the YAML code
3. Tested examples that work with the current version are preferred

Community examples are attributed to their original authors.
