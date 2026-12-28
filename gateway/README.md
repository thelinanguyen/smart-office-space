# Smart Pod gateway

The gateway runs on an Ubuntu laptop. It receives occupancy reports from
the ESP32 over MQTT and uses them to check in reservations, release unused
time or protect a booking when the evidence is uncertain. A local Flask
dashboard displays the sensor status and calendar side by side.

The gateway and dashboard share a SQLite database. Closing the browser
leaves the gateway running, so it can still make booking decisions.

[Try the calendar without hardware](#try-the-calendar-without-hardware) · [Run the live demo](#run-the-live-demo) · [View the architecture](../docs/architecture.md)

## Where to start reading

| File or folder | Purpose |
| --- | --- |
| [start.py](start.py) | Starts the broker if needed, then launches the MQTT subscriber and dashboard. |
| [timers.py](timers.py) | Validates test timings and compares saved settings with ESP32 reports. |
| [mqtt-demo.sh](mqtt-demo.sh) | Configures a local Mosquitto broker, creates credentials and tests message delivery. |
| [mqtt_handler.py](mqtt_handler.py) | Validates incoming reports, checks for silence and tracks continuous vacancy. |
| [booking.py](booking.py) | Defines reservation rules and provides a command-line calendar. |
| [database.py](database.py) | Creates SQLite tables, rejects duplicate reports and exposes the latest booking state. |
| [app.py](app.py) | Handles dashboard requests, booking forms and Helsinki time conversions. |
| [templates/](templates/) and [static/](static/) | Contain the dashboard layout, live status panel and stylesheet. |
| [requirements.txt](requirements.txt) | Lists the Python dependencies for MQTT and Flask. |
| [tests/](tests/) | Contains automated booking, telemetry and dashboard checks, plus local integration tests. |

## Set up the Python environment

Run all commands in this guide from the **gateway directory**. From the
repository root, enter it with `cd gateway`. The gateway uses its own Python
environment, separate from the Zephyr environment.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest
```

## Try the calendar without hardware

Start the dashboard with a separate practice database.

```bash
.venv/bin/python app.py --db practice.db
```

Open [Pod 01](http://127.0.0.1:5000/). Create a future meeting with a
generic label, try an overlapping time, then cancel the original booking.
The dashboard rejects overlaps and allows adjacent bookings. For example,
a meeting ending at 10:30 leaves 10:30 available for the next one.

This standalone dashboard has no live reports or automatic booking
transitions. Press Ctrl+C before starting the full demo on the same port.

## Run the live demo

For filming with the special Quick demo firmware, follow the
[short recording guide](../docs/demo.md). Run `python3 start.py --developer`
or its alias `--quick-demo` for the **User** and **Developer** tabs on the
isolated test calendar. The regular launcher has no timer controls.

The gateway reads the saved grace and minimum absence each time it evaluates
bookings. An explicit `--grace-seconds` also updates the saved test grace.
It sends vacancy and green settings on `control/pod-01/demo/timers` as a
non-retained QoS 0 message. Two big-endian unsigned 16-bit integers give
the durations in seconds. A final byte enables return on vacancy (1) or
timeout only (0). The gateway retries every five seconds until the ESP32
echoes those three values in the `timers` array of a fresh report.
Mismatched reports cannot authorize check-in or release. Older demo firmware
without this field can still run its original Quick demo timings, but cannot
confirm or apply edits to device settings.

### First-time setup

1. Follow the [hardware guide](../docs/hardware-setup.md) to prepare the
   board and Ubuntu packages. The broker needs Mosquitto, its client tools
   and OpenSSL.
2. Start the broker with the laptop’s current Wi-Fi IPv4 address. For
   example, run `bash mqtt-demo.sh 192.168.0.108` if that address belongs
   to the laptop. Wait for the MQTT test to pass and leave the terminal open.
3. In another terminal, follow the [connected firmware guide](../firmware/README.md#connected-build).
   The build embeds the broker address and device key. If either changes,
   update the configuration, rebuild and flash the board again.

The broker uses unencrypted MQTT on port 1884. Use a trusted lab network.
The default configuration directory is `~/.config/smart-pod-demo/`. If
`XDG_CONFIG_HOME` is set, the tools use `smart-pod-demo/` under that directory.
Keep the credentials, firmware builds and local databases private.

### Everyday startup

With the configured ESP32 powered on, run the launcher from `gateway/`.

```bash
python3 start.py --grace-seconds 30
```

The launcher reuses a running broker or starts one from the saved settings.
It then starts one subscriber for `pod.db` and the [local dashboard](http://127.0.0.1:5000/).
Allow about a minute for PIR warm-up after powering on the board. Look for
fresh heartbeat messages in the terminal. Use `--grace-seconds 300` for a
five-minute arrival window.

Press Ctrl+C to stop the processes the launcher started. A broker that was
already running stays open. If a managed process exits, restart the launcher.

## How booking decisions work

First, the subscriber receives state changes, heartbeats and diagnostics
at MQTT QoS 1. It checks each message before storing it. Only healthy
`OCCUPIED` and `VACANT` reports give a definite occupancy result. The gateway
starts with `UNKNOWN` and returns to it on broker loss or after 30 seconds
without an accepted report.

Next, the gateway evaluates the calendar as messages arrive and during
silence. The following rules apply to a booking that has started.

| Situation | Booking decision |
| --- | --- |
| Healthy occupancy is confirmed, including when someone is already there | Check in the booking. |
| After check-in, confirmed vacancy and continuous quiet for at least 11 minutes or one-third of the original duration, whichever is longer | Release the remaining time. |
| Presence is uncertain at the start | Wait for arrival during the grace period. |
| Healthy vacancy reports cover the start through the deadline | Release the remaining time once a qualifying report arrives at or after the deadline. |
| Evidence is insufficient at the deadline | Protect the booking. A late arrival can still check in. |
| An active booking reaches its end | Mark it completed, even if the pod remains occupied. |

The ESP32 needs **ten minutes of quiet** to confirm vacancy. The gateway’s
**30-second demo grace period** starts at the scheduled booking time.
Thus, a no-show release requires confirmed vacancy by the time the meeting
starts. A single vacant reading at the deadline is insufficient.

After check-in, the gateway counts the ESP32's continuous quiet time
(`quiet_ms`), including vacancy confirmation, capped by uninterrupted healthy
reports since check-in. Detected activity resets the timer. A missing report,
sensor fault or restart starts a new observation window. Release requires a
fresh `VACANT` report at or beyond the limit. For a 30-minute booking this
takes at least 11 minutes, and for a 60-minute booking it takes 20 minutes.
A very still occupant can look absent to the sensors.

Only consecutive heartbeats can extend an existing vacancy interval.
Reports must be less than 15 seconds apart. A sequence gap, restart,
reconnect announcement, sensor uncertainty or estimated delay over two
seconds breaks continuity. The delay estimate compares device uptime with
the gateway’s monotonic clock. It cannot reveal a constant delay already
present in the first sample.

If the gateway stops, timed decisions pause. On restart, SQLite retains the
reservation history, while the gateway waits for fresh occupancy evidence.
See the [recorded trials](../docs/test-report.md#same-occupancy-different-decisions)
for two examples of how this affects a booking.

## Inspect the calendar and reports

The [dashboard](../docs/architecture.md#reading-the-dashboard) refreshes
every three seconds. It reads SQLite independently, so the last report
can still look fresh briefly after the broker disconnects. Changing the
calendar date only filters the schedule. The status panels show the present.

### Command-line calendar

The following example uses the same practice calendar as the standalone
dashboard. Omit `--db practice.db` to use the live calendar. Durations are
in minutes. Replace `1` with the ID of the future reservation to cancel.

```bash
.venv/bin/python booking.py --db practice.db create "Meeting A" --in-minutes 10 --duration 30
.venv/bin/python booking.py --db practice.db list
.venv/bin/python booking.py --db practice.db cancel 1
```

For an exact start, replace `--in-minutes 10` with `--start` followed by a
future ISO timestamp including its UTC offset. SQLite stores UTC. The CLI
shows laptop local time and the dashboard uses Europe/Helsinki.

### SQLite history

In a second terminal, inspect recent reports and booking events with the
SQLite command-line tool.

```bash
sqlite3 -header -column pod.db 'SELECT received_utc, sequence, occupancy, sensor_health FROM telemetry ORDER BY id DESC LIMIT 5'
sqlite3 -header -column pod.db 'SELECT * FROM booking_events ORDER BY id DESC LIMIT 5'
```

A stored report describes a past observation. A timeout does not add a new
sensor row. For current booking states use the `booking_states` view or
`booking.py list`. The `reservations.status` column only tracks creation
and cancellation.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Dashboard port already in use | Stop any previous launcher or standalone Flask process, or use `python3 start.py --port 5050` and open port 5050. |
| Gateway already running for this database | Use one subscriber per database. The launcher already starts one. |
| Broker address unavailable | Check that the laptop still has the configured Wi-Fi address. |
| No fresh reports | Check `wifi status`, `net iface` and `telemetry` in the ESP32 serial shell. Select `telemetry event` because the gateway ignores periodic raw samples. |

## Tests without hardware

Run the standard suite or focus on the simulated no-show scenarios.

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest -v tests/test_gateway.py -k no_show
```

The optional integration tests use temporary databases and local brokers.
They require the broker tools and free loopback ports 1884 and 5059.

```bash
.venv/bin/python -m pytest -q tests/mqtt_smoke.py tests/stack_smoke.py
```

These tests exercise duplicate handling, the 30-second silence timeout,
startup, simulated device restart and broker recovery. The [experiment
guide](../experiments/README.md) covers the physical Wi-Fi interruption trial.
