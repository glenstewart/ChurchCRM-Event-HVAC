# Deployment warnings

- Examples document the original church installation, not a verified replacement installer.
- The production service layout puts **all** Python files from `calendar-sync/` and `hvac-controller/` into `/opt/church-event-integration/calendar`.
- Only deploy after validating Type/Calendar ID 3, room mappings, thermostat entities, time zone and Velair sensors for the target site.
- The included systemd services **perform live changes**. Do not enable them until the dry-run and guarded-pilot acceptance procedures have passed.
- Never copy an existing production `sync-production/`, `hvac-h4-pilot/`, secrets or backups into GitHub.
- A timer enabling process should back up files and current state, stop the timer, install the candidate sources, verify read-only commands, run one service manually, then enable the timer.
- There is no new-church installer in this snapshot. Automating deployment safely requires environment-dependent engineering and further testing.
