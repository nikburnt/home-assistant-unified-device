# Unified Device

Unified Device is a Home Assistant custom integration that presents multiple
representations of one physical device as a single logical device. A native
local integration can remain the preferred control path while Matter, or any
other compatible integration, provides automatic fallback.

[![Open your Home Assistant instance and add this repository to HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=nikburnt&repository=home-assistant-unified-device&category=integration)

## Behavior

Each config entry creates one logical Home Assistant device with manually
reviewed components:

- select two or more source devices representing the same physical hardware;
- review suggested same-domain entity matches and their priority order;
- expose capabilities unique to only one source as independent components;
- read state from the highest-priority healthy source;
- send an action to one capable source and fall back only when communication or
  observable confirmation fails;
- detect recovery from both changed and repeated state reports;
- keep a working fallback authoritative while a recovered higher-priority
  source reports a conflicting discrete state;
- restore source priority after agreement or a successfully confirmed action.

Unified Device never broadcasts one action to multiple sources, synchronizes
source states, or changes source Entity Registry entries. Existing dashboards
and automations continue to work.

## Supported domains

The first release supports:

- `switch`
- `sensor`
- `binary_sensor`
- `button`
- `event`
- `number`
- `select`
- `update`

Sources in one component must belong to the same domain. Explicit cross-domain
adapters are planned for a later release.

Event components forward only new events from the active source. Existing event
timestamps are not replayed during setup, source recovery, or failover.

## Failure handling

Failover occurs when a source is missing, disabled, `unknown`, `unavailable`,
raises an explicit communication error, or does not confirm an observable
command before the configured timeout.

Report age alone does not make a source unhealthy. A functional operation
error, such as an unavailable firmware server or rejected parameters, fails
only that operation and does not change source health or retry through another
integration.

## Diagnostics

Every logical device includes:

- **Routing Problem** — a problem binary sensor;
- **Routing Status** — `primary`, `failover`, `mixed`, `conflict`, or
  `degraded`;
- **Last Routing Change** — timestamp of the latest routing transition;
- **Verbose logging** — a configuration switch that promotes detailed runtime
  messages for this logical device only. It is off by default and restored
  after a restart.

Home Assistant diagnostics include source order, current routes, states,
`last_reported`, degradation reasons, conflicts, and the latest 20 routing
transitions. Credentials and private source integration data are excluded.
Conflict, failover, and recovery transitions are also written to the Home
Assistant log without repeating an unchanged conflict.

## Installation

### HACS

1. Use the button above to add this repository to HACS as an Integration.
2. Download Unified Device in HACS.
3. Restart Home Assistant.
4. Open **Settings -> Devices & services -> Add integration** and select
   **Unified Device**.

### Manual

Copy `custom_components/unified_device` into the `custom_components` directory
of the Home Assistant configuration and restart Home Assistant.

## Configuration

1. Name the logical device.
2. Select source devices in their default priority order.
3. Enable manual components when automatic discovery cannot distinguish channels.
4. Review every suggested component.
5. Reorder source entities per component when needed, omit a component, or add
   same-domain components manually.

Only enabled Entity Registry entries are offered. If a source is enabled later,
use **Reconfigure** to add it. Reconfiguration presents existing components
before new suggestions and retains their stable logical entity identities.

The confirmation timeout is configurable per logical device under
**Configure**. It applies only to actions whose result can be observed safely,
such as switching, selecting an option, or setting a number.

## Roadmap

A later release will add explicit transformations for combining semantically
equivalent entities whose domains, units, state values, or action schemas do
not match exactly. Version 0.1 intentionally routes only same-domain sources so
that every conversion remains visible and user-controlled.

## Development

The test baseline is Home Assistant 2026.8.1 on Python 3.14.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m pytest -q
ruff check custom_components tests
ruff format --check custom_components tests
```

## License

[MIT](LICENSE)
