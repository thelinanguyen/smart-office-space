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
is insufficient to authorize a booking release. No reservation logic runs yet.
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
Otherwise the booking waits for arrival and becomes PROTECTED at the grace
deadline (30 seconds by default, use 300 for five minutes). A late arrival
can still check in. No automatic release is implemented. A checked-in booking
remains checked in until the scheduled end, even during communication loss.
At the end, a non-cancelled booking becomes COMPLETED.

Run `booking.py list` again to see changes. It reads the SQLite view
`booking_states`, which uses the latest event for each reservation.
The underlying reservations.status column only tracks creation/cancellation.
While the gateway is stopped, transitions pause. After restart it evaluates the
current time and starts with UNKNOWN occupancy until fresh telemetry arrives.
