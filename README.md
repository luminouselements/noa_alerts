# NOAA Florida Alerts for Meshtastic

Fetch active National Weather Service alerts for a configured NOAA weather
zone and broadcast new alerts to a Meshtastic node over TCP.

This project uses the public NOAA API, formats each alert to fit within the
configured Meshtastic message limit, and keeps a local cache of processed alert
IDs to prevent duplicate broadcasts.

## Features

- Fetches active alerts from `api.weather.gov`.
- Filters alerts with a NOAA weather-zone identifier.
- Deduplicates alerts by NOAA alert ID.
- Formats alert type, area, start/end time, and a concise description.
- Sends one message to a configured Meshtastic channel.
- Retries temporary NOAA API failures with exponential backoff and jitter.
- Coordinates local script runs and shared Meshtastic senders with lock files.
- Writes runtime activity and errors to a log file.

## Requirements

- Python 3.8 or later.
- A Meshtastic node reachable over TCP.
- Network access to `api.weather.gov`.
- A configured Meshtastic channel index on the node.

Python dependencies:

```text
requests
meshtastic
python-dotenv
protobuf
pypubsub
```

## Install

Clone or copy this directory, then create a virtual environment.

### Linux

```sh
cd /scripts/NoaAlerts
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

### Windows PowerShell

```powershell
cd C:\scripts\NoaAlerts
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` before the first run. The script loads `.env` automatically when
`python-dotenv` is installed. Process environment variables take precedence over
`.env` values. Never commit `.env` or runtime cache/log files.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `NOAA_ZONE` | `FLC057` | One or more comma-separated NOAA weather-zone IDs, for example `FLC057,FLC055`. |
| `MESHTASTIC_NODE_IP` | `192.0.2.1` | Host name or IP address of the Meshtastic node. Replace this documentation-only placeholder with your node's address. |
| `MESHTASTIC_CHANNEL` | `2` | Channel index configured on the Meshtastic node. |
| `MAX_MESSAGE_LENGTH` | `200` | Maximum number of characters in a broadcast. |
| `INTERFACE_STABILIZATION_DELAY` | `3` | Seconds to wait after opening the Meshtastic interface. |
| `RADIO_BUFFER_CLEAR_DELAY` | `6` | Seconds to wait between alert broadcasts. |
| `NOAA_RETRIES` | `5` | Maximum NOAA API fetch attempts. |
| `NOAA_RETRY_DELAY` | `2` | Base retry delay in seconds. |
| `NOAA_MAX_RETRY_DELAY` | `60` | Maximum retry delay in seconds. |
| `NOAA_JITTER_PERCENT` | `0.25` | Maximum random variation applied to retry delays. |
| `MAX_CACHE_ENTRIES` | `500` | Maximum processed alert IDs retained in the cache. |
| `CACHE_FILE` | `/scripts/logs/processed_alerts.txt` | Processed-alert cache path. |
| `LOG_FILE` | `/scripts/logs/noaa_alerts.log` | Runtime log path. |
| `LOCK_FILE` | `/scripts/logs/noaa_alerts_lock.pid` | Short-run local lock path. |
| `LOCK_EXPIRY_MINUTES` | `5` | Age after which an expired local lock is cleared. |
| `GLOBAL_MUTEX_LOCK` | `/tmp/meshtastic-node.lock` | Shared Meshtastic radio lock path. |

### Finding the right zone

NOAA has different zone types for different alert coverage. Browse Florida
zones at <https://api.weather.gov/zones?area=FL>, then choose the zone IDs
relevant to the hazards and locations you want to monitor. A county code,
public forecast zone, and marine zone are not interchangeable; you may need
more than one. For example, a Hillsborough County and Tampa Bay setup could
use:

| Code | Type | Example coverage |
| --- | --- | --- |
| `FLC057` | County | Hillsborough County (for example, county-based tornado, severe storm, or flash flood alerts) |
| `FLZ151` | Public forecast zone | Coastal Hillsborough |
| `FLZ251` | Public forecast zone | Inland Hillsborough |
| `GMZ830` | Marine zone | Tampa Bay waters (for marine alerts) |

These are example zones; choose according to the area and alert types you need.
For a specific location, query NOAA's points endpoint with its latitude and
longitude, for example
<https://api.weather.gov/points/27.9506,-82.4572> for Tampa. The response
includes `county`, `forecastZone`, and `fireWeatherZone` URLs; use the zone ID
at the end of the relevant URL. NOAA's zone catalog is also available at
<https://api.weather.gov/zones?area=FL>.

Set `NOAA_ZONE` to one ID or a comma-separated list, with no spaces required,
for example:

```dotenv
NOAA_ZONE=FLC057,FLZ151,FLZ251,GMZ830
```

Use zone IDs such as `FLC057`, not zone names or county names.

## Run

From the project directory:

```sh
python noa_alerts.py
```

The script exits successfully after a pass with no new alerts or with all new
alerts queued. `CACHE_FILE` prevents the same NOAA alert ID from being
broadcast again on later runs.

If an alert already exists in the cache, remove the cache entry or cache file
only when you intentionally want to re-broadcast it.

## Scheduling

Run the script periodically and give it time to finish between runs. For Linux,
an example five-minute offset schedule is:

```cron
1-56/5 * * * * cd /scripts/NoaAlerts && /usr/bin/timeout 45 /usr/bin/python3 /scripts/NoaAlerts/noa_alerts.py >> /scripts/logs/noa_alerts_cron.log 2>&1
```

The script acquires `GLOBAL_MUTEX_LOCK` internally on systems that support
`fcntl`. Do not wrap this script in a second `flock` using the same lock path.
When scheduling other Meshtastic senders, use that same path so they serialize
access to the radio.

On Windows, create a Task Scheduler task that runs the virtual environment's
Python executable with `noa_alerts.py` as the argument. Set **Start in** to the
project directory and ensure the `.env` or task environment provides the
desired node configuration.

## Message example

```text
⚠️ NOAA Flood Advisory
📍 Hillsborough
📅 Nov 29 8:30AM until Nov 29 12PM
ⓘ Flooding may continue in low-lying areas...
```

Severity values `Extreme` and `Severe` use the emergency emoji. Other severities
use a warning emoji. Excessively long descriptions are truncated to preserve
the configured character limit.

## Logs and runtime files

By default, runtime activity is written to
`/scripts/logs/noaa_alerts.log`. The cache and local lock are also stored under
`/scripts/logs/`. Ensure the account running the script can create and update
these paths.

Expected log entries include successful NOAA fetches, skipped duplicate alerts,
lock contention, Meshtastic connection failures, and broadcast attempts.

## Publishing checklist

- Keep `.env` out of source control.
- Use a zone ID appropriate for the target service area.
- Confirm the Meshtastic TCP node is reachable from the host.
- Confirm the channel index is configured on the node.
- Test with `python noa_alerts.py` before installing a scheduler.
- Verify log and cache permissions on the deployment host.
- Back up `processed_alerts.txt` if the alert history is operationally important.

## Security

Do not expose Meshtastic node credentials or private network information in
issues or committed configuration. Restrict the node's TCP interface to trusted
devices. Runtime configuration and logs may contain local network details.
See [SECURITY.md](./SECURITY.md) for private vulnerability reporting.

## License

This project is distributed under the [MIT License](./LICENSE).
