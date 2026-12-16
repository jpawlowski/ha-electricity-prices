# Architecture Overview

This document describes the technical architecture of the Electricity Prices & Planning custom component for Home Assistant.

## Directory Structure

```text
custom_components/electricity_prices/
├── __init__.py              # Setup and unload of a connection
├── config_flow.py           # Config flow entry point
├── const.py                 # Constants and configuration keys
├── data.py                  # Runtime data on the config entry
├── diagnostics.py           # Diagnostic data for troubleshooting
├── api/                     # Price sources
│   ├── provider.py          # What every price source implements
│   ├── exceptions.py        # What every price source raises
│   └── tibber/              # Tibber: client (GraphQL) and provider (translation)
├── logic/                   # Pure computation, no Home Assistant imports
├── coordinator/
│   ├── base.py              # One coordinator per price channel
│   ├── channel_data.py      # The prices entities read
│   └── price_store.py       # Prices kept across restarts
├── config_flow_handler/
│   ├── config_flow.py       # Connect, reconfigure, reauth
│   ├── subentry_flow.py     # Add a home, change its settings
│   ├── schemas/             # probatio schemas
│   └── validators/          # Reading the account behind the credentials
├── entity/                  # Base entity
├── sensor/                  # Price sensors
├── utils/
│   ├── currency.py          # Units prices are shown in
│   └── providers.py         # Creates the price source an entry names
└── translations/en.json
```

`entity_utils/` is part of the permitted package set in [`AGENTS.md`](../../AGENTS.md) but does not exist until
something needs it.

## Core Components

### Connections and channels

A config entry is a connection to one price source and holds its credentials. Each subentry is a price channel of that
source, such as a home: it has its own coordinator, its own device and its own entities.

### Price sources

**Directory:** `api/`

`ElectricityPricesProvider` is the only thing the rest of the integration knows about a source. It returns the account
with its channels, and the prices of a channel as `ElectricityPricesInterval`. A new source is a subpackage of `api/`, a
branch in `utils/providers.py` and a step in the config flow.

### Data Update Coordinator

**Directory:** `coordinator/`

- It checks every 15 minutes whether prices are missing, and sends a request only then. Tomorrow's prices count as
  missing from 13:00 in the timezone of the European day-ahead auction.
- A failed request leaves the known prices in use while they cover the current time. Rejected credentials always start
  reauthentication.
- Entities are updated on every quarter hour by the clock, independent of requests.
- `time` is the moment the channel shows, read anew at every update and quarter hour and fixed in between. An
  `ElectricityPricesTimeShift` moves it into the past; the computation in `logic/` takes it as its `TimeSource`.
- `price_store.py` keeps the prices of all channels of an entry in one file under `.storage/`. After a restart they are
  used at once, and a request follows only if some are missing.

### Config Flow

**Directory:** `config_flow_handler/`

Adding a subentry has to reload the entry, which Home Assistant leaves to an update listener. That listener is the one
owner of reloads, so reauth and reconfigure finish with `async_update_and_abort` while it exists.

### Base Entity

**Package:** `entity/`

Provides common functionality for all entities in the integration:

- Device information
- Unique ID generation
- Coordinator integration
- Availability tracking

**Key class:** `ElectricityPricesEntity` (in `entity/base.py`)

## Platform Organization

Each platform (sensor, binary_sensor, switch, etc.) follows this pattern:

```text
<platform>/
├── __init__.py              # Platform setup: async_setup_entry()
└── <entity_name>.py         # Individual entity implementation
```

Platform entities inherit from both:

1. Home Assistant platform base (e.g., `SensorEntity`)
2. `ElectricityPricesEntity` for common functionality

## Data Flow

```text
price source ──► provider ──► coordinator (one per channel) ──► entities
  (its API)    (translates)   (ElectricityPricesChannelData)
```

## AI Agent Context

Agent-facing content is layered so each piece is loaded only when it is relevant:

| Layer                             | Loaded                      | Contains                                          |
| --------------------------------- | --------------------------- | ------------------------------------------------- |
| `AGENTS.md`                       | always                      | project identity, workflow rules, validation loop |
| `.agents/instructions/*.md`       | per touched file            | passive style rules for one file type             |
| `.agents/skills/*/SKILL.md`       | when a task matches         | active procedures for a specific kind of work     |
| `docs/development/`, `docs/user/` | when a human or agent reads | explanations, decisions, guides — this document   |

Style rules belong in `.agents/instructions/`, procedures belong in a skill, explanations belong in `docs/`.

One copy of each instruction file serves two agents: GitHub Copilot and VS Code match its `applyTo` glob string,
Claude Code matches the same patterns via `paths` (a YAML list, one pattern per item) and reaches the same files
through the `.claude/rules/instructions` symlink. Codex and OpenCode have no comparable file-triggered mechanism —
their nested `AGENTS.md` support keys off the working directory or the files read, not on file-type patterns — so
they rely on the root `AGENTS.md` plus the pointers each skill carries.

The skill catalogue, the symlink layout that makes one directory work for every agent vendor, and the rules for writing
a new skill are documented in [`.agents/skills/README.md`](../../.agents/skills/README.md).

For working with AI coding agents in this repository, see [`AI_AGENTS.md`](./AI_AGENTS.md).

## Key Design Decisions

Architectural and design decisions made during development are records in [decisions/](decisions/README.md).

## Extension Points

To add new functionality:

### Adding a New Platform

1. Create directory: `custom_components/electricity_prices/<platform>/`
2. Implement `__init__.py` with `async_setup_entry()`
3. Create entity classes inheriting from platform base + `ElectricityPricesEntity`
4. Add platform to `PLATFORMS` in `__init__.py`

### Adding a New Service Action

1. Create service action handler in `service_actions/<service_name>.py`
2. Define service action in `services.yaml` (legacy filename) with schema
3. Register service action in `__init__.py:async_setup()` (NOT `async_setup_entry`)

### Modifying Data Structure

1. Update `coordinator/channel_data.py`
2. Adjust the translation in the `provider.py` of every price source
3. Update entity property implementations to match new structure

## Testing Strategy

- **Unit tests:** Test individual functions and classes in isolation
- **Integration tests:** Test coordinator with mocked API
- **Fixtures:** Shared test fixtures in `tests/conftest.py`

Tests mirror the source structure under `tests/`.

## Dependencies

Core dependencies (see `manifest.json`):

- `aiohttp` - Async HTTP client
- Home Assistant 2026.12.0+ - Platform requirements

Development dependencies (see `requirements_dev.txt`, `requirements_test.txt`).
