---
id: 20261229-octopus-germany-login
status: accepted
---

# Log in to Octopus Energy Germany with email and password, in a client of our own

## Context

Octopus Energy Germany has a GraphQL API with a public schema, but no access meant for customers. The schema marks the
login with email and password as deprecated since 2026-03-18, to be removed on or after 2026-09-21. On 2026-12-29 it was still
there, and the integration `thecem/octopus_germany` still used it with real accounts.

## Decision

The source uses that login, stores both values in the config entry and logs in again when the token ends. Its client is
part of the integration: it needs one login and three queries.

A login that worked before counts as wrong only when Octopus names one of the codes for wrong credentials. Octopus has
refused correct logins for days with another code, and asking the user for a new password would not have helped.

## Considered options

- **API key.** Not deprecated and can be revoked, but the schema names an error for accounts without API access, and no
  way is known for German customers to get a key.
- **Storing only the refresh token.** Keeps the password off the disk, but the token is short-lived, so Home Assistant being off for a
  while would end the login. The provider interface would also need a way to store changed credentials.
- **A PyPI library.** A look at PyPI under the obvious names found none, and `thecem/octopus_germany` brings a client of its own as well.

## Consequences

- The source stops working when Octopus removes this login; the login then has to be rebuilt.
- Nobody working on this repository has a dynamic Octopus contract. Changes are tested against answers in the form of the
  schema only.
