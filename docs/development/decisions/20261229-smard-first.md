---
id: 20261229-smard-first
status: accepted
---

# Ask SMARD first, and keep Energy-Charts as a reserve

## Context

The service of exchange prices without an account asked Energy-Charts first and SMARD behind it, a choice recorded with
[the price components](20261229-price-components.md) and the record before it. The API of Energy-Charts was
[reported unavailable](https://github.com/evcc-io/evcc/discussions/34886) in mid-October 2026, and our own requests on
29 December 2026 got no answer: every price of that service came from SMARD, for the same zones.

## Decision

The service is SMARD. Energy-Charts is asked only for what SMARD failed for or has a gap in, and after a failure not for a
day, so that it costs nothing while it is down. Its name appears only in the attribution and the diagnostics, for what it
delivered. This replaces the order of the two that the earlier records state.

SMARD is read file by file, and a file is kept until a price that is due is missing from it.

## Considered options

**Drop Energy-Charts.** One dependency less, but the files of SMARD are undocumented, and then nothing would stand in
for a user without a token.

**Keep the order and lengthen the pause.** Every installation would go on asking a service that does not answer first.

## Consequences

- When SMARD publishes the prices of the next day is not documented; 13:00 Central European Time is assumed, as for the
  other sources.
- The zones stay those that SMARD publishes under CC BY 4.0.
