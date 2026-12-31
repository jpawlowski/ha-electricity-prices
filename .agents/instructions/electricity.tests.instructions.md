---
name: "Electricity Tests"
description: "When a change earns a test and when not, what a test may cost, and what the shared setup already gives"
applyTo: "tests/**/*.py"
paths:
  - "tests/**/*.py"
---

# Test Rules of This Integration

How to write a test: `haci.tests` and `blueprint.tests`. This file decides whether there should be one, and wins where
`blueprint-lessons` asks for a regression test after every bug.

## When a change earns a test

- **Always, where an error costs money** (prices, costs, the plan of a charge), **switches something wrongly**
  (appliances, batteries, heat pumps), **loses data** (stored prices, settings, a migration, the move from another
  integration) **or shows a credential.**
- **For a bug a user could have met, and for a finding of a review only where it falls under the line above or could come
  back unnoticed.** Otherwise the fix and the reason in the commit are enough.
- **Not for** wording, order or layout of texts, a constant, a default, what the type checker, Ruff, Hassfest or a check in
  `script/hooks/` already refuses, what Home Assistant itself does, or a branch that only logs.

## How it stays small

- **Extend the test that sets up the same thing before you write a new one.** Search `tests/` for the function and for the
  entity first. A new file needs a behaviour no file covers.
- **No Home Assistant where the logic can be tested alone.** `logic/` and `api/` import none, so their tests take neither
  `hass` nor `init_integration`. Test the wiring once, not every value through it.
- **Parametrize over behaviours, never over variants of shared code**: not over all languages, all sensors, all price
  sources or all appliances where the same lines run. Loop inside one test and name the variant in the assertion, or take
  the one variant that differs.
- **One setup, several checks**, for calls that change nothing, such as inputs an action refuses.
- **No product of parameters** where the two do not influence each other. Cover each value once.
- **Before you remove or merge a test, break the code on purpose** and see another test fail.

## What it may cost

- **Budget: at most one new test function for each behaviour in the pull request's description**, and fewer lines of tests
  than of code. More is a reason to say why in the description.
- **A case that takes more than 15 s of processor time fails the run**, unless it carries `@pytest.mark.slow("why")`. First look for
  the cause: idle rounds of a test clock, a setup per value, days simulated that show nothing new.
- **Random or simulated cases: a handful as a rule, the rest marked `exhaustive`.** `script/hooks/test.pre.sh` says when
  those run; a new area needs its path there.
- **Keep the shared prices in `tests/conftest.py` in the shape of a day.** Prices without a clear valley and peak send every
  setup through all steps of the relaxation, which made it several times slower.
- **Let a test clock run with `settle()` from `tests/blueprints/clock.py`**, never with a fixed number of `sleep(0)`.
