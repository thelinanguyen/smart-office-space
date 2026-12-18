# Phase 6.1 — Receive and store pod telemetry

The Python gateway reads the same broker settings as the firmware build. Run one
gateway per database. Use the existing gateway virtual environment, separate from
Zephyr's. On a new machine, run these commands from the gateway directory.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt pytest
```

## Try it with the ESP32

1. Keep the existing demo broker running. If it is stopped, start it from
   this directory with `bash mqtt-demo.sh 192.168.0.108` using the laptop's
   current Wi-Fi address. The flashed firmware must use that address and key.
   The demo broker uses unencrypted MQTT on a trusted LAN.
2. In a separate terminal in this directory, run `.venv/bin/python mqtt_handler.py`.
   Use the default environment for both commands. The gateway reads
   `~/.config/smart-pod-demo/broker.conf` and `gateway.key` itself.
   The ESP32 should be in event mode. Use `telemetry event` in Minicom if
   necessary. Allow at least one 10-second heartbeat interval.
3. In a third terminal in this directory, inspect accepted messages.

```bash
sqlite3 -header -column pod.db 'SELECT received_utc, sequence, occupancy, sensor_health FROM telemetry ORDER BY id DESC LIMIT 5'
```

The terminal shows the live interpretation. SQLite contains the original reports.
A previous row saying VACANT is historical evidence only. A timeout does not
create a fictional sensor report. Stop the gateway with Ctrl+C.

## How to read the code

- Follow `on_connect` → `on_message` → `Gateway.receive` in `mqtt_handler.py`.
  Paho runs the callbacks while the Python program calls `client.loop()`.
  The subscriber requests QoS 1 for occupancy, heartbeat and diagnostics.
  Raw samples are excluded. In periodic-only mode the gateway will time out.
- `decode` checks the firmware fields. The standalone mqtt_test diagnostic
  and broker-test strings are intentionally ignored. They are not measurements.
- `record` in `database.py` compares the sequence and uptime with the latest
  accepted row. Different topics share the firmware sequence counter, so gaps
  are normal. A new boot may restart the counter. Earlier known boots stay
  retired even across a gateway restart. The schema assumes one pod.
- `check_timeout` runs even during silence. After 30 seconds without an
  accepted report, on broker loss or on startup, occupancy is UNKNOWN.
  Only OK readings of OCCUPIED or VACANT yield a definite live result.
  POSSIBLY_VACANT is inconclusive and must not release a reservation.

The gateway uses UTC for stored receipt times and a monotonic clock for timeouts.
Within one boot, it compares elapsed device uptime against local elapsed time
to reject samples lagging by 30 seconds or more relative to the best observed
offset. This cannot prove the age of the first sample after startup or a new
boot, or distinguish an unseen old boot from a new boot. A fresh receipt alone
is insufficient to authorize a booking release. See Phase 6.4 for the full release criteria.
The database currently grows with each accepted report.

## Tests without hardware

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m pytest -q -s tests/mqtt_smoke.py
```

The second command takes about 32 seconds and requires Mosquitto and its CLI
tools. It starts a temporary broker on 127.0.0.1 port 1884, using separate
credentials and a temporary SQLite database. It exercises invalid input, a
valid heartbeat, duplicate rejection and the real silence timeout.

## Phase 6.2 — Local reservations for Pod 01

Run from the gateway directory. The MQTT process can keep running. Use a generic
meeting label without personal information. To rehearse separately, add
`--db practice.db` before the subcommand on every line.

```bash
.venv/bin/python booking.py create "Meeting A" --in-minutes 10 --duration 30
.venv/bin/python booking.py list
.venv/bin/python booking.py cancel 1
```

Replace 1 with the ID you intend to cancel. For an exact future start use
`--start '2027-01-08T10:00+02:00'` instead of `--in-minutes 10`. Supply the
UTC offset for that date. Duration is in minutes. SQLite stores UTC and the
CLI displays the laptop's local time.

A slot includes the start and excludes the end. A 10:00–10:30 booking allows
another booking at 10:30. Creating and cancelling each write one booking event
in the same SQLite transaction as the reservation change. Cancellation is only
available before the start. Cancelled slots can be booked again.

```bash
sqlite3 -header -column pod.db 'SELECT * FROM booking_events ORDER BY id DESC LIMIT 5'
```

## Phase 6.3 — Timed booking transitions

Restart the Python subscriber to enable the decision loop. Leave the broker
and ESP32 running. Run one gateway for the database.

```bash
.venv/bin/python mqtt_handler.py --grace-seconds 30
```

In another terminal in the same directory, try a short meeting.

```bash
.venv/bin/python booking.py create "Demo" --in-minutes 1 --duration 2
.venv/bin/python booking.py list
```

The gateway evaluates due reservations on MQTT activity and during silence.
A fresh, healthy OCCUPIED reading at or after the start checks the booking in,
including when someone is already there. Presence does not establish identity.
Otherwise the booking waits for arrival. Phase 6.4 evaluates vacancy at the
grace deadline (30 seconds by default, use 300 for five minutes). A late
arrival can still check in to a protected booking. A checked-in booking
remains checked in until the scheduled end, even during communication loss.
At the end, active bookings become COMPLETED.

Run `booking.py list` again to see changes. It reads the SQLite view
`booking_states`, which uses the latest event for each reservation.
The underlying reservations.status column only tracks creation/cancellation.
While the gateway is stopped, transitions pause. After restart it evaluates the
current time and starts with UNKNOWN occupancy until fresh telemetry arrives.

## Phase 6.4 — No-show release

A waiting reservation can become RELEASED if consecutive healthy VACANT
reports cover the entire grace period. Start the gateway and obtain a VACANT
reading before the meeting starts. POSSIBLY_VACANT is insufficient. The ESP32
uses its own ten-minute quiet timer independently of the gateway grace period.

The gateway waits for an accepted report at or after the deadline. The maximum
gap between reports is strictly under 15 seconds (10-second heartbeat plus
margin). This is stricter than the 30-second connection timeout. A sequence
gap, change of boot, restart, observed disconnection, sensor uncertainty or
estimated delay over two seconds interrupts the evidence. The delay estimate
uses the best observed offset between device uptime and local monotonic time.
It cannot detect a constant delay already present on the first observation.

If evidence is insufficient, the booking becomes PROTECTED. It cannot then
be automatically released. CHECKED_IN also blocks release. RELEASED is final
and frees the remaining interval for a new reservation. Use booking_states
or booking.py list for availability, since reservations.status alone does
not include automatic transitions. The gateway must be running to decide.

Run the simulated scenarios without a broker, hardware or changes to pod.db.

```bash
.venv/bin/python -m pytest -v tests/test_gateway.py -k no_show
```

## Phases 6.5 and 6.6 — Local calendar and dashboard

Keep Mosquitto and the MQTT gateway running for live measurements and timed
transitions. In another terminal, from the gateway directory, run

```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Open [the local dashboard](http://127.0.0.1:5000/). This development server
binds to loopback only. Stop it with Ctrl+C. To practice calendar operations
with a separate database, use `.venv/bin/python app.py --db practice.db`.
A standalone practice database has no sensor updates or timed transitions.

1. Pick a future Helsinki date and start time, a duration in minutes and a
   generic meeting label. Submit the form to create a reservation.
2. Try an overlapping time. The same booking code as the CLI rejects it.
3. Cancel the future reservation and inspect recent booking activity.

Flask serves the initial page and handles form submissions. The browser
requests /live every three seconds to refresh the schedule, current status
and latest events without clearing the new reservation form. The schedule
date only filters the reservation list. Occupancy and booking now refer to
the present. Unreserved means there is no active calendar entry.

The web process reads accepted SQLite samples. It cannot immediately observe
a broker disconnect. The last sample may appear fresh until 30 seconds pass.
The independent MQTT process owns release decisions. Keep both processes on
the same database for a live demo. Times use Europe/Helsinki and the form
rejects ambiguous or skipped local times at daylight saving transitions.

## Start the demo from one terminal

After the first broker setup and Python dependency installation, run from
the repository root on Ubuntu. Stop any previous standalone Flask and gateway
processes before switching. The original demo broker can remain running.

```bash
python3 gateway/start.py
```

The launcher reads the previously configured address, starts the broker
if needed, then starts the subscriber and local dashboard. Open
[Pod 01](http://127.0.0.1:5000/). Use `--grace-seconds 300` for five minutes.
Ctrl+C stops only children started by this command. A pre-existing broker
is left alone. If a managed process exits, restart the launcher. An external
broker can be restarted independently while the gateway retries.

The dashboard displays an upcoming reservation countdown in the last hour
using the browser clock. Its signal indicator reflects report freshness.
Follow [the Wi-Fi setup guide](../firmware/README.md#optional-automatic-wi-fi-association)
once to enable joining without the serial shell.

From gateway/ run `.venv/bin/python -m pytest -q tests/stack_smoke.py` to
exercise startup, device restart simulation, broker interruption and recovery
on localhost with temporary databases. Requires free loopback ports 1884
and 5059. These tests do not exercise physical radio reconnection.

## Interpreting the live status

Initializing means warm-up. Checking means healthy or still accumulating
samples without a confirmed decision. Occupied — verifying vacancy keeps
the previous presence visible during the quiet period. These labels do not
confirm an arrival or authorize release. Offline means no recent telemetry
for 30 seconds. A new gateway with no reports displays Awaiting data.
Sensor fault means a fresh failure report. For the release algorithm, a
repeated VACANT announcement restarts the evidence window, even if a quick
Wi-Fi reconnect did not cause a sequence gap.
