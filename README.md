# ChurchCRM-Event-HVAC

## Event-Based HVAC Automation for ChurchCRM and Home Assistant using Velair

A working, church-specific integration that synchronizes a **Google Calendar** event feed into **ChurchCRM**, then reads ChurchCRM event-room assignments to request temporary **Home Assistant / Velair** thermostat temperatures.

> **Status: v0.1.0 Beta — original-installation baseline.** The calendar synchronization and HVAC controller operated in production in December 2026, including an observed heating-event lifecycle. Room names, thermostat entity IDs, ChurchCRM import IDs and time zone are **specific to the original installation** and must be adapted and tested before deployment elsewhere. The offline regression suite passes in GitHub Actions. An independent live clean-install acceptance test has not been performed.

![System flow](docs/architecture-infographic.png)

## Architecture

```mermaid
flowchart TD
    G[Google Calendar: temporary event and location source]
    C[ChurchCRM: central event repository]
    H[Home Assistant + Velair]
    T[Church thermostats]
    G -->|ICS feed, Python sync| C
    C -->|Event + room inventory, Python HVAC controller| H
    H -->|Temporary temperature setpoint| T
```

- **Browser extension** (`browser-extension/`): adds a structured room, address and online URL entry workflow to Google Calendar.
- **Calendar importer** (`calendar-sync/`): ingests recurring and individual events from a private ICS feed, stores a protected import mapping, and updates ChurchCRM through its API.
- **HVAC controller** (`hvac-controller/`): reads ChurchCRM import records and Velair state, requests 69°F heating or 72°F cooling for eligible designated rooms, and preserves human overrides.
- **Deployment examples** (`deployment/`): Linux systemd scheduling examples. Review and adapt before enabling.
- **Tests** (`tests/`): regression tests and the tests embedded in modules.
- **Documentation** (`docs/`): user guide, developer notes, operations and security.

## Read this first

1. [Quick start](QUICKSTART.md) — safe local setup, test order and deployment prerequisites.
2. [In-depth usage](USER_GUIDE.md) — events, overrides, changes, safety and recovery.
3. [Developer guide](DEVELOPER.md) — file-by-file architecture, test strategy, assumptions.
4. [Security policy](SECURITY.md) — credential isolation and safe publication.

For other installations, read [Site adaptation](docs/SITE_ADAPTATION.md) before deployment.

## Important distinctions

This system requests **temporary setpoint changes**, not HVAC operating modes. Velair remains responsible for scheduling and deciding whether equipment runs. An OFF thermostat may ignore a temperature request; the controller does not turn it on.

The automatic calendar importer uses fixed ChurchCRM **Type ID 3** and **Calendar ID 3** in the included snapshot. The Home Assistant entities and room mapping also come from the original church. **Do not enable production writes without validating all IDs and replacing the mappings.**

Google Calendar remains a temporary authoring source. The intended future architecture starts from ChurchCRM after sufficient native location entry support becomes available.

## Observed production acceptance

The original installation completed a live heating-event lifecycle, including preconditioning, renewal of an owned temporary override, and natural expiration back to the scheduled temperature. Logs verify setpoints and override states, not measured room temperature or energy savings. Cooling-season operation and independent installations have not undergone equivalent live acceptance testing.

## Release policy

This beta preserves the original production baseline. The project owner selected [CC0 1.0 Universal](LICENSE). Third-party materials retain their own terms. A safe source-staging helper is available; no automated live installer or independent live deployment is certified.
