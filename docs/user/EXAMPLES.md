# Examples

Replace `sensor.my_home_current_electricity_price` with the entity ID of your home.

## Notify when electricity is cheap

```yaml
automation:
  - alias: "Electricity is cheap"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.my_home_current_electricity_price
        below: 20
    actions:
      - action: notify.notify
        data:
          message: "Electricity costs {{ states('sensor.my_home_current_electricity_price') }} ct/kWh now."
```

## Calculate costs in the energy dashboard

Choose **Current electricity price (energy dashboard)** as the entity with the current price. The energy dashboard reads
every price in the base currency unit and would take cents for euros.

## Show the price on a dashboard

```yaml
type: history-graph
title: Electricity price
hours_to_show: 24
entities:
  - entity: sensor.my_home_current_electricity_price
```

## Related Documentation

- [Configuration Reference](./CONFIGURATION.md)
- [Getting Started](./GETTING_STARTED.md)
