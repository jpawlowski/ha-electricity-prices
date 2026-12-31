# What your appliances use

The integration can remember how much energy and time the runs of your household appliances took, per program, and say what to expect of the next one. There is nothing to set up, and it adds no entities.

The [appliance blueprints](automation-examples.md#appliance-blueprints-dishwasher-washing-machine-dryer) report their runs themselves when you give them an energy meter. You can also report runs from your own automation or under **Settings** > **Tools** > **Actions**.

## Name the appliance

Give exactly one of the two:

| Field | When |
|---|---|
| `appliance_device_id` | The appliance is a device in Home Assistant, such as a Home Connect washer |
| `appliance_name` | It is behind a smart plug; any name you choose. Upper and lower case do not matter; 100 characters at most |

## Record a run

```yaml
action: electricity_prices.record_appliance_run
data:
    appliance_name: Washing machine
    appliance_type: washing_machine
    program: Cotton 40
    energy_kwh: 0.72
    duration:
        hours: 2
        minutes: 40
```

| Field | Meaning |
|---|---|
| `energy_kwh` | What the run used. Required |
| `duration` | How long it took. Required |
| `program` | The program, if known |
| `appliance_type` | `washing_machine`, `dryer` or `dishwasher`, for the usual value while nothing is recorded |

A run that cannot be one is not recorded, and the response says why: shorter than 5 minutes or longer than 12 hours (`implausible_duration`), or less than 0.01 or more than 15 kWh, or more than 4 kW on average (`implausible_energy`). The response is `recorded`, `reason` and `runs`, the number of runs now kept for the program.

## Ask what to expect

```yaml
action: electricity_prices.get_appliance_estimate
data:
    appliance_name: Washing machine
    program: Cotton 40
response_variable: estimate
```

| Response | Meaning |
|---|---|
| `energy_kwh` | Median energy of the runs counted |
| `duration_minutes` | Median duration of the runs counted |
| `source` | `program`: runs of this program. `appliance`: runs of the appliance's other programs, or of all of them if you named none. `typical`: the usual value for the kind of appliance. `none`: nothing is known and no kind is given; energy and duration are `null` |
| `runs` | How many runs the values come from |

Give only `appliance_type`, without a device or a name, to ask about the appliance of that kind whose run was recorded last, for example how long your dryer takes. The response then also has `appliance_device_id` and `appliance_name`, which say which one it was: one is filled in, and both are `null` where none is recorded.

A run that lasted less than half as long as usual for its program was probably cancelled and does not count. This needs something to compare with: with two runs far apart, the one nearer the usual duration of the kind of appliance counts, and without a kind both do. A single run counts as it is, also a cancelled one, and so do several cancelled runs once they are the majority; [forget](#forget) the program to start over. Runs without a program are not judged this way.

Upper and lower case do not matter in program names either. A program name in another language, for example after you change the language of the appliance, starts anew.

### The usual values

These stand in until your own appliance has run once.

| Kind | Energy | Duration |
|---|---|---|
| Washing machine | 0.6 kWh | 3 h |
| Dryer | 1.4 kWh | 2.5 h |
| Dishwasher | 0.8 kWh | 3 h |

- Washing machine: 0.6 kWh per wash of an efficient new machine ([co2online](https://www.co2online.de/energie-sparen/strom-sparen/strom-sparen-stromspartipps/waschmaschine-trockner/)); almost three hours in the Eco 40-60 program ([ÖKO-TEST](https://www.oekotest.de/freizeit-technik/Eco-Programm-der-Waschmaschine-Ist-das-wirklich-sparsamer_11505_1.html)).
- Dryer: 1.4 kWh per cycle, the average of the dryers sold in the EU in 2020; a heat pump dryer alone takes 1.0 kWh ([European Commission](https://energy-efficient-products.ec.europa.eu/product-list/tumble-dryers_en)). The duration is an assumption: we found no source for a typical one.
- Dishwasher: 0.8 kWh per cycle, the average of 2020 ([European Commission](https://energy-efficient-products.ec.europa.eu/product-list/dishwashers_en)); Eco programs take two to four hours ([bewusst haushalten](https://bewusst-haushalten.at/artikel/eco-programm)).

## Forget

```yaml
action: electricity_prices.forget_appliance_runs
data:
    appliance_name: Washing machine
```

With `program` only that program is forgotten, without it everything about the appliance. The response `forgotten` is the number of runs removed.

## What is kept

- The last 10 runs of each program, 20 programs per appliance and 20 appliances. The one unused for longest makes room.
- When you remove an appliance's device from Home Assistant, its runs go with it.
- Everything goes when you delete the last account of the integration.
- The diagnostics download contains the numbers, without the names of appliances and programs.
