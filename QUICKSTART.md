# Quick start — safely review and test

**This repository is an original-installation snapshot. It is not yet a universal one-command installer.** Initial development/testing belongs on a separate Linux machine, not the church's live server.

Read [Site adaptation](docs/SITE_ADAPTATION.md) before configuring a different church.

## Prerequisites

- Linux with Python 3.12 (original deployment: Linux Mint 22.3)
- Home Assistant with a working Velair integration, if using HVAC control
- ChurchCRM 7.8.8 API access and rights to create/update imported events
- Chrome for the optional event/location extension
- A private HTTPS Google Calendar ICS feed (if Google Calendar remains the source)
- Network connectivity to ChurchCRM and Home Assistant APIs

## Safe local checkout

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

**Do not create production credentials or run `--apply` / `--production` yet.**

Preferred complete offline regression command:

```bash
python tools/run_offline_tests.py
```

## Prepare a fresh runtime directory

From the repository root, run:

```bash
python tools/stage_runtime.py --destination ~/church-event-hvac-evaluation
cd ~/church-event-hvac-evaluation
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

The destination must not already exist. This helper copies only source and dependencies, not secrets or state, and does not install or enable services. It preserves the flat module layout required by the original software. Do not use it to upgrade a live installation.

## Browser extension

In Chrome, visit `chrome://extensions`, switch on Developer mode, and choose **Load unpacked**. Select `browser-extension/` (the directory with `manifest.json`), then reload Google Calendar. Use the location selector in the **full event editor**; choose rooms, an external address and/or an online URL. `TBD` deliberately means no HVAC association.

Illustrated guide: [Google Calendar Location Guide](docs/google-calendar-location-guide.pdf).

## Preparation for ChurchCRM

The *existing* source code expects exactly these local secret-file names in the directory containing `calendar_sync.py`:

- `calendar-url.txt` — one private HTTPS ICS URL
- `churchcrm-url.txt` — ChurchCRM base URL (http or https on a trusted network)
- `churchcrm-api-key.txt` — ChurchCRM API key

Use file mode 0600, dedicated service ownership and a nonpublic directory. Do not commit secrets. **Type ID 3 and Calendar ID 3 are hardcoded**; create and independently verify the correct dedicated import type/calendar or update the source with tests before doing anything live.

To inspect an already downloaded, non-sensitive ICS fixture without writing to ChurchCRM, from the single-directory production layout:

```bash
python calendar_sync.py --file sample.ics --dry-run
```

**Review before running:** dry-run still queries the ChurchCRM API, so it requires the API configuration. For totally offline ICS inspection use `calendar_reader.py --file sample.ics`.

## HVAC preparation

The same service directory needs:

- `homeassistant-url.txt` — Home Assistant API base URL
- `homeassistant-token.txt` — Home Assistant long-lived access token

Check `hvac_event_reader.py` mapping, all room labels, entity IDs, manual Velair season selection and Velair automatic scheduling before any actual thermostat requests.

Default `hvac_calendar_multi.py` is read-only. `--production` issues real thermostat commands for **every configured eligible room** and should only be used after reviewing the complete [User Guide](USER_GUIDE.md), [Developer Guide](DEVELOPER.md) and [Security Notes](SECURITY.md).

## Server deployment

Systemd example units are under `deployment/`. These examples expect a shared Python directory under `/opt/church-event-integration/calendar` and a locked-down `calendar-sync` service user. They are not an installer. Review their paths and the effect of `--apply`/`--production` before enabling timers. **Do not install them over an existing production configuration just to evaluate this repository.**

## Limits of this snapshot

- The room/entity mapping and time zone are fixed in Python.
- Import Type/Calendar IDs are fixed.
- No clean-install acceptance test for a new church has been completed.
- Existing production databases, secrets, and event inventories are intentionally excluded.
