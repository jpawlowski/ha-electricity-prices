---
id: 20261230-smard-alone
status: accepted
supersedes: 20261229-smard-first
---

# Drop Energy-Charts, so that every service stands for itself

## Context

Energy-Charts stood behind SMARD, inside the service of that name: a combination that nobody could choose and that only
showed in the attribution and the diagnostics. Its API has answered with errors since mid-October 2026, again with 503 on
30 December 2026. It needed pauses, a gap check and credits of its own beside those that services already have.

## Decision

The services of exchange prices are SMARD, ENTSO-E and Nord Pool, each on its own. What one lacks, the next one that the
user chose delivers. There is no reserve inside a service.

## Considered options

**Keep it as a reserve.** It did not deliver for more than two months, and SMARD failing is what a second chosen service
is for. A user without a token has no stand-in for SMARD then, except Nord Pool at their own risk.

**Offer it as a service of its own now.** A service that does not answer is nothing to choose.

## Consequences

- Look at Energy-Charts again in April 2027. If its API answers reliably by then, it comes back as a service of its own,
  with its own entry in the list and its own zones and license terms, never as part of another service.
- Entries that name a service `energy_charts`, from before any release, are still read as SMARD. A returning service
  needs another key, or that reading has to go first.
- While SMARD is the only service and fails, there are no new prices; the integration keeps those it has.
