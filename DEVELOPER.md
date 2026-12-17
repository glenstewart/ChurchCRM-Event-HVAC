# Developer documentation

## Source layout and dependencies

- `calendar-sync/calendar_reader.py` — iCalendar read-only inspector, Eastern time zone, legacy/current LOCATION grammar, room aliases.
- `calendar-sync/calendar_sync.py` — 90-day import, recurring occurrence identity, ChurchCRM API calls, SQLite mapping, write-ahead intent, manual recovery, suspension, backups.
- `hvac-controller/hvac_event_reader.py` — ChurchCRM GET `/api/events`; filters import Type 3, inactive, roomless, invalid, out-of-window and midnight ambiguity; maps rooms to ten entity IDs.
- `hvac-controller/hvac_decision.py` — season and eligible-room decision logic.
- `hvac-controller/hvac_controller.py` — Home Assistant state reads and Velair gating.
- `hvac-controller/hvac_lifecycle.py` — override lifecycle planning.
- `hvac-controller/hvac_journal.py` — SQLite ownership records.
- `hvac-controller/hvac_recovery.py` — interrupted/uncertain action reconciliation.
- `hvac-controller/hvac_executor.py` — guarded two-step temperature requests, per-zone isolation and observation.
- `hvac-controller/hvac_calendar_multi.py` — CLI and live-production dispatch.
- `browser-extension/` — Chrome MV3 scripts and manifest, v0.2.2.

Production originally used **one Python directory** for all modules. This repository separates source for readability, while `tools/run_offline_tests.py` stages a single temporary merged directory for tests. A future installer should follow the same deployment layout or implement a proper Python package.

## Data path

1. Private Google Calendar HTTPS ICS feed → recurrence expansion.
2. Stable identity derived from UID and (for recurring events) original recurrence ID → ChurchCRM importer Type 3 and dedicated import calendar 3.
3. The imported ChurchCRM record's `Text` contains location information first; oversized descriptive text is separated by `--- Google Calendar details ---`.
4. GET `/api/events` → active imported events with valid structured rooms → Home Assistant entity set.
5. GET `/api/states` → Velair season, schedule enablement, diagnostics and per-thermostat override sensors. Diagnostics are reported for visibility but do not globally veto ChurchCRM scheduling; individual zones continue through the existing independent execution path.
6. POST `/api/services/climate/set_temperature` only if authorization, ownership and event window checks succeed.
7. Persist observed ownership state in SQLite; let Velair expire overrides naturally.

The church's installed IDs and room names are configuration **assumptions**, not portable API standards.

## LOCATION grammar

Current form resembles:

```text
ROOMS: Sanctuary; Gym | Address:  | URL:
```

The real data may have a trailing blank after `URL:`; ChurchCRM can strip it. `TBD` encodes no designated rooms. Legacy `ADDRESS:` syntax is also supported. Semicolons delimit multiple room names. The extension has no published stable API schema; changes must be tested against both reader and import.

## Calendar importer protections

The synchronizer maintains a keyed SQLite mapping from source occurrences to ChurchCRM event IDs, plus source row snapshots, active state, missing counters, removal counters and meta suspension state.

Automatic removal policy: require two successful missing observations, limit to five non-recurring removals per day and two recurring-series removals per day, guard against more than 20% disappearance, refuse empty-source auto-deactivation and suspend all changes on critical inconsistencies. Writes are journaled before HTTP calls and verified through ChurchCRM reads. No automatic hard deletion. Recovery/approval requires explicit and scoped review.

Key CLI modes: `--dry-run` (nonwriting preview), `--apply` (live sync), `--production-status`, `--production-review`, `--production-approve TOKEN`, `--inspect-pending`, `--recover-pending`, `--recover-id ID`. Some repair commands **change local state** even when they do not issue ChurchCRM writes. Never reapply an unknown pending write before inspection.

## HVAC lifecycle

- Event heat 69°F / cool 72°F; two-hour Velair override, 120-minute preconditioning.
- Manual season selector and Velair automatic scheduling must be in known eligible states.
- No commands to change HVAC operating modes.
- When a thermostat target already equals the event target, send a brief adjacent setpoint (68→69 or 73→72) to trigger Velair's external-adjustment hold; verify each stage.
- Do not override a human's active pause; ownership inferred conservatively from observed start/end/target.
- Renew an owned override only when necessary to cover the conditioning interval.
- On uncertainty, isolate the affected thermostat and reconcile; do not retry blindly.
- Locks prevent overlapping controller processes; importer and HVAC timer use a shared flock to serialize their jobs.
- Default controller mode is read-only. `--production` is unattended live mode; `--apply` is selected-thermostat pilot mode with explicit confirmation.

## Tests

Run from repository root:

```bash
python tools/run_offline_tests.py
```

The test runner compiles all copied Python source, creates a temporary single-directory stage, and runs embedded module self-tests plus standalone regression suites; it does not contact ChurchCRM or Home Assistant. External Python dependencies are required. The original project team verified **106 HVAC tests** prior to production; this repository snapshot has not yet been clean-install validated.

GitHub Actions checks syntax/automated tests on every push/PR if the repository has Actions enabled. Never set CI secrets for live services or run `--apply`/`--production` in CI.

See [Site adaptation](docs/SITE_ADAPTATION.md) for current customization instructions.

## Maintainer improvement backlog

1. Move timezone, ChurchCRM Type/Calendar IDs, room names and Home Assistant entity IDs to validated external configuration.
2. Build a dry-run-first installer with systemd unit templates and rollback.
3. Add fixture-driven integration tests for different ChurchCRM versions and Velair releases.
4. Retain third-party notices and review dependency terms; the project owner selected CC0 1.0 Universal.
5. Design native ChurchCRM event/location authoring and remove the temporary Google Calendar source when practical.
6. Build printable monthly calendar generation as a separate future component (not yet included).
