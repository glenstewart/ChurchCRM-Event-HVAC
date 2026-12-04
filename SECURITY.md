# Security and responsible disclosure

## Publish only sanitized source

This snapshot intentionally excludes API keys, Home Assistant bearer tokens, private iCal URLs, production SQLite databases, actual event data and log exports. The `.gitignore` blocks common secret/state filenames, but **it is not a guarantee against an accidental commit of a different credential filename**.

Before every release:

1. Check all files, commit history, and binaries for credentials, internal IP addresses, private calendar URLs and personal/church event records.
2. Never commit `calendar-url*.txt`, `churchcrm-api-key.txt`, `churchcrm-url.txt`, `homeassistant-token.txt`, `homeassistant-url.txt`, `*.ics`, SQLite state, backups or service logs.
3. Restrict credential files to mode 0600, and service directories/state to the dedicated service user.
4. Keep ChurchCRM HTTP traffic on a trusted private network, or configure HTTPS for untrusted paths. Never expose an API key to the public Internet.
5. Use separate minimal-privilege ChurchCRM and HA access where supported. Avoid credentials in command-line arguments and journald output.
6. Do not connect test/CI jobs to live church services.
7. Restore or rotate exposed credentials immediately, including credentials accidentally pushed to a private repository.

The controller can set physical temperatures. Keep the repository private until mappings, authorization boundaries and installation instructions are verified for the target environment.

Report security concerns privately to the repository owner; do not post live credentials in an issue.
