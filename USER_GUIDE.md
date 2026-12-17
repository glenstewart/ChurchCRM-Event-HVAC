# User and administrator guide

## What the system does

Google Calendar temporarily supplies event and location information. A scheduled importer writes dedicated ChurchCRM events. An independent Home Assistant controller reads active ChurchCRM import events and acts only on designated room assignments. It does not manage event attendance or edit native ChurchCRM events.

## Creating events

Use the Chrome extension with Google Calendar's full event editor. Select one or more church rooms, enter an external address when relevant, and optionally provide a meeting URL. The extension encodes these selections in the Google Calendar LOCATION field, alongside event date, time and description. **An event without a designated church room does not request HVAC adjustments.** Select `TBD` when the room is unknown; `TBD` cannot be combined with a designated room.

The current extension's consolidated labels include **Sanctuary** (three mapped thermostats) and **Gym** (two mapped thermostats). Other room labels in this original church's snapshot: FELLOWSHP HALL, OFFICES, FLC CLASS HALL, FOYER and 2s & 3s. Check the code for exact matching.

## Schedules

The original deployment runs calendar synchronization at :00 and :30, and the HVAC controller at :05 and :35 each hour (America/New_York). This creates a five-minute nominal gap after each calendar run. The calendar importer tracks 90 days of upcoming events. The HVAC controller reads seven days and preconditions starting 120 minutes before eligible events.

## Heating and cooling

| Property | Heating Season | Cooling Season |
| --- | ---: | ---: |
| Event setpoint | 69°F | 72°F |
| Normal unoccupied Velair baseline *in the original church* | 58°F | 82°F |
| Override length | 120 minutes | 120 minutes |
| Preconditioning | 120 minutes before | 120 minutes before |

Heating/cooling season is selected **manually** in Velair. The controller sends **temperature setpoint commands only**, never turns a thermostat on or changes heat/cool/off. Velair handles ordinary scheduling and equipment state. An OFF unit may ignore a temperature request. Human-initiated overrides take precedence.

A successful controller-created override is renewed if needed to cover the remaining event, but not cancelled programmatically at event end. It expires naturally; therefore the event target may persist after the scheduled end. Overlapping/contiguous events in the same room may extend the required interval.

## Monitoring

From the production service directory, using the dedicated service account:

```bash
.venv/bin/python calendar_sync.py --production-status
.venv/bin/python calendar_sync.py --production-review
.venv/bin/python hvac_calendar_multi.py --status
.venv/bin/python hvac_calendar_multi.py
```

The last command is **read-only**. `--production` is the **live**, all-room HVAC mode. `--apply` on `calendar_sync.py` can modify ChurchCRM. Inspect logs and pending states after an interruption.

View systemd logs:

```bash
sudo journalctl -u church-calendar-sync.service -n 50 --no-pager
sudo journalctl -u church-hvac.service -n 50 --no-pager
```

## Protective behavior

The importer avoids automatic hard deletion. It requires consecutive successful observations before considering a disappearance and enforces caps: five non-recurring removals/day, two recurring series/day, and a 20% disappearance threshold. Suspicious changes suspend synchronization rather than slowly deleting events. A pending API write is **not blindly retried**. Administrative review/approval and recovery modes exist in the synchronizer; use them only after consulting `DEVELOPER.md` and reviewing the current database backup.

The HVAC controller checks the Velair season, automatic scheduling/diagnostics, thermostat/override state and its persistent ownership journal. Conflicting or ambiguous manual adjustments cause it to abstain. One thermostat's transient problem is isolated from others where possible. An interrupted command is not blindly repeated.

## Recovery and operations

**Do not delete SQLite files or reset ownership to cure a production error.** Keep the journal, take a copy of current state and inspect `--production-status` / `--inspect-pending` before deciding what to do. The original deployment's state directories are `sync-production/` and `hvac-h4-pilot/`.

When changing rooms or thermostats, confirm the exact entity IDs in Home Assistant and test in a nonproduction environment. Do not rely on the code's current mappings at another church.

See [Site adaptation](docs/SITE_ADAPTATION.md) for the exact configuration locations and validation sequence.

## Limitations

All-day events whose ChurchCRM times look like midnight-to-midnight are treated conservatively. Unknown room assignments are rejected for HVAC interpretation. The importer may preserve large title/description overflow in ChurchCRM event Text; the data layout is intentionally structured. The existing product is tailored to a single church and requires manual site adaptation; external configuration and a live installer are future improvements.
