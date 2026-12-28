# Smart Space Booking gateway

The gateway runs on an Ubuntu laptop. It receives ESP32 occupancy reports
over MQTT, checks whether the readings are reliable and updates reservations
in SQLite. The Flask dashboard shows **physical occupancy** and **booking
status** side by side. Closing the browser leaves the gateway running.

## Choose a mode

| Goal | ESP32 firmware | Calendar |
| --- | --- | --- |
| [Try the calendar](#try-the-calendar-without-hardware) | None | `practice.db` |
| [Run the live demo](#run-the-live-demo) | `build_pod_auto_wifi` or `build_pod_mqtt` | `pod.db` |
| [Adjust timers for testing](#developer-mode) | `build_pod_quick_demo` | `quick-demo.db` |

## Set up the Python environment

From the repository root, enter `gateway/` and create a Python environment
separate from Zephyr's. The lab setup uses Python 3.12.

```bash
cd gateway
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest
```

Run the remaining commands from **`gateway/`**. Open [Pod 01](http://127.0.0.1:5000/)
after starting your chosen mode. Press Ctrl+C before switching modes.

## Try the calendar without hardware

```bash
.venv/bin/python app.py --db practice.db
```

Create a future reservation, try an overlapping time, then cancel the
original. Adjacent bookings are allowed. This runs the dashboard alone,
so there are no live readings or automatic booking decisions.

## Run the live demo

### First-time setup

1. Follow the [hardware guide](../docs/hardware-setup.md#first-time-setup)
   to prepare the ESP32 and install Mosquitto, its client tools and OpenSSL.
2. Run `bash mqtt-demo.sh 192.168.0.108`, replacing the example address with
   the **laptop's Wi-Fi IPv4 address**. Wait for the MQTT test to pass and
   leave the broker running.
3. In a second terminal, follow the [connected build instructions](../firmware/README.md#connected-build)
   through flashing. Skip the broker step if it is already running.

Use a trusted lab network. MQTT on port 1884 is unencrypted. Keep the
broker settings and keys in `~/.config/smart-pod-demo/` private. If
`XDG_CONFIG_HOME` is set, the tools use that directory's `smart-pod-demo/`
subfolder instead. A changed broker address or device key requires a new
firmware build and flash.

### Everyday startup

Power on the configured ESP32 and start the launcher.

```bash
python3 start.py
```

The launcher starts the MQTT subscriber and dashboard. It reuses a running
broker or starts one from the saved configuration. Ctrl+C stops only the
processes the launcher started.

Allow about a minute for PIR warm-up. Look for a heartbeat every 10 seconds
in the terminal and **Sensor OK** on the dashboard. The dashboard refreshes
every three seconds. To allow five minutes for arrival instead of the default
30 seconds, launch with `python3 start.py --grace-seconds 300`.

## Developer mode

Flash the [developer firmware](../README.md#optional-developer-mode) once,
then start the matching gateway.

```bash
python3 start.py --developer
```

1. Open [Developer](http://127.0.0.1:5000/developer). Choose **Normal** or
   **Quick demo**, or enter custom values in seconds.
2. Click **Save timers** and wait for **ESP32 confirmed**. This means a fresh
   device report matches the saved vacancy and manual green settings.
3. Switch to **User**, check sensor health and book a test slot.

Both tabs and both presets use the same isolated test calendar and demo
MQTT topics. Settings persist across restarts. Save changes before booking
because they also affect active test reservations. The older `--quick-demo`
flag runs the same mode.

<details>
<summary>How the ESP32 and gateway share timer settings</summary>

The gateway applies arrival grace and minimum absence locally. An explicit
`--grace-seconds` also updates the saved test grace. The gateway sends
vacancy duration, green timeout and the return policy to
`control/pod-01/demo/timers` every five seconds until the ESP32 reports
matching values. The [five-byte command](../firmware/src/demo_timers.h)
uses QoS 0 and is never retained. Changing vacancy duration resets the
detector's quiet timer.

</details>

## How booking decisions work

| Situation | Gateway action |
| --- | --- |
| Booking starts with confirmed occupancy, or someone arrives later | Check in the booking. |
| Occupancy is uncertain or vacant at the start | Wait for arrival during the grace period. |
| Healthy vacancy reports cover the start through the grace deadline | Release the no-show on the first qualifying report at or after the deadline. |
| The gateway cannot verify the full grace period | Protect the reservation. A late arrival can still check in. |
| Someone leaves after check-in | Release unused time once vacancy is confirmed and the continuous absence reaches the limit. |
| An active booking reaches its scheduled end | Mark it completed even if someone is still inside. |

**No-show.** The pod must already be confirmed vacant when the booking
starts. A single vacant reading at the deadline cannot establish that
nobody arrived. A reconnect breaks continuity, as shown in the
[Wi-Fi interruption trial](../docs/test-report.md#same-occupancy-different-decisions).

**Early departure.** The absence must last at least the longer of the
configured minimum and one-third of the original booking. The time spent
confirming vacancy counts toward this limit. With regular settings, a
30-minute booking requires 11 minutes away and a 60-minute booking
requires 20. A detected return resets the timer.

**Missing data.** A sequence gap, sensor fault or gap of 15 seconds or
more breaks the evidence needed for release. The gateway returns to
`UNKNOWN` on broker loss or after 30 seconds without an accepted report.
The dashboard reads SQLite independently, so it can briefly show the
last reading after a disconnect.

## Inspect the calendar and reports

### Command-line calendar

Use the practice database to try the booking commands. Replace `1` with
the ID printed when you create the reservation.

```bash
.venv/bin/python booking.py --db practice.db create "Meeting A" --in-minutes 10 --duration 30
.venv/bin/python booking.py --db practice.db list
.venv/bin/python booking.py --db practice.db cancel 1
```

Omit `--db practice.db` for the regular calendar or use `--db quick-demo.db`
for developer mode. The CLI shows laptop local time, the dashboard uses
Helsinki time and SQLite stores UTC.

### SQLite history

Use the database from the [mode table](#choose-a-mode). These examples
read the regular calendar.

```bash
sqlite3 -readonly -header -column pod.db \
  'SELECT received_utc, sequence, occupancy, sensor_health FROM telemetry ORDER BY id DESC LIMIT 5'
sqlite3 -readonly -header -column pod.db \
  'SELECT * FROM booking_events ORDER BY id DESC LIMIT 5'
```

A timeout leaves the last sensor row unchanged. For current booking states,
use the `booking_states` view or `booking.py list`. The `reservations.status`
column tracks only creation and cancellation.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| Dashboard port in use | Stop the old dashboard or add `--port 5050` to the launcher and open [port 5050](http://127.0.0.1:5050/). |
| Gateway already running | Use one subscriber per database. The launcher already starts one. |
| Broker address unavailable | Check that the laptop still has the configured Wi-Fi address. |
| No fresh reports | Check the firmware matches the launcher mode. On the ESP32, check `wifi status`, `net iface` and `telemetry`. Use `telemetry event` to resume booking reports. |
| Waiting for ESP32 confirmation | Check the developer build is flashed. Stop the launcher and any separately started demo broker, then restart the launcher to refresh topic permissions. |

## Tests without hardware

Run the standard suite with simulated sensor reports and temporary databases.

```bash
.venv/bin/python -m pytest -q
```

The optional integration tests use a local Mosquitto broker and free
loopback ports 1884 and 5059. They cover message delivery, timeouts,
reconnection and developer timer confirmation with a simulated ESP32.

```bash
.venv/bin/python -m pytest -q tests/stack_smoke.py tests/mqtt_smoke.py
```

## Code map

| Start here | What to look for |
| --- | --- |
| [start.py](start.py) and [mqtt-demo.sh](mqtt-demo.sh) | Service startup, credentials and broker permissions |
| [mqtt_handler.py](mqtt_handler.py) | MQTT validation, freshness and continuous vacancy |
| [booking.py](booking.py) and [database.py](database.py) | Reservation rules, CLI and SQLite history |
| [app.py](app.py), [templates](templates/) and [static](static/) | Flask routes, dashboard views and styling |
| [timers.py](timers.py) | Presets, input validation and ESP32 confirmation |
