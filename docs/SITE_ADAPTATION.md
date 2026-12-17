# Adapting the beta to another church

This beta preserves the original installation's operational code. There is no external configuration loader yet. Adapt a separate checkout before staging the runtime; never edit a running installation as an experiment.

## Site settings

| Setting | Source location | Original value |
| --- | --- | --- |
| Time zone | calendar-sync/calendar_reader.py: ZONE | America/New_York |
| Import event type | calendar-sync/calendar_sync.py: TYPE_ID; hvac-controller/hvac_event_reader.py: inventory type filter | 3 |
| Import calendar | calendar-sync/calendar_sync.py: CALENDAR_ID | 3 |
| Room labels | browser-extension/rooms.js: CHURCH_ROOMS; calendar-sync/calendar_reader.py: ROOMS | Seven original labels |
| Legacy room aliases | browser-extension/content.js; calendar-sync/calendar_reader.py: ALIASES | Sanctuary and Gym aliases |
| HVAC mapping | hvac-controller/hvac_event_reader.py: ROOMS and ENTITIES | Ten original climate entities |
| Event temperatures | hvac-controller/hvac_decision.py: TARGETS | 69°F heat, 72°F cool |
| Adjacent setpoints | hvac-controller/hvac_lifecycle.py; hvac-controller/hvac_calendar_multi.py transport allowlist | 68→69, 73→72 |
| Preconditioning | hvac-controller/hvac_event_reader.py: inventory | 120 minutes |
| Velair hold | Velair External Adjustments settings | 120 minutes |
| Service schedule | deployment timer examples | :00/:30 import; :05/:35 HVAC |

Do not assume that changing a single temperature constant is sufficient: lifecycle, transport, recovery and tests must agree. The beta assumes Fahrenheit. Keep the original temperature and timing policy unless you have reviewed all affected logic and tested the changes. The read-only calendar reader's original Sanctuary mapping omits SANCTUARY W; the HVAC reader explicitly adds it. Align both mappings for a new site.

## Room mapping procedure

1. Inventory actual Home Assistant climate entity IDs and matching Velair override sensors. The controller derives override sensor IDs as sensor.velair_<climate object ID>_override. Verify the four global Velair entities listed in hvac_controller.py.
2. Choose unique room labels without semicolons, pipes or line breaks. Use identical labels in the extension and Python reader.
3. Update the Python room-to-destination mapping and HVAC destination-to-entity mapping. Update or remove original legacy aliases in both languages. Ensure every mapped destination exists.
4. Update the import IDs consistently. Use a dedicated ChurchCRM event type and calendar, never an existing native event type. Verify the IDs using the ChurchCRM API.
5. Update affected test fixtures and assertions; run the offline suite. Do not weaken safety assertions simply to obtain a passing result.
6. Stage a fresh runtime using the Quick Start guide. Supply local credentials only after review. Check the read-only inventory and dry-run before any writes.
7. Validate with a dedicated test calendar and a supervised, unoccupied thermostat pilot before enabling live services. Confirm manual overrides are preserved, OFF equipment is not turned on, and holds expire naturally.

## Deployment boundary

The original church passed live heating acceptance. Other sites must validate their own APIs, entity IDs, temperature units, Velair settings and equipment behavior. Offline tests cannot certify physical HVAC operation. Do not reuse another site's SQLite state or secrets. Keep backups and disable timers before changing a live configuration.
