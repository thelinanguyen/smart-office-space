# Smart Pod experiments

These experiments show how the prototype detects movement, how often
it sends MQTT messages and what happens to a reservation when the ESP32
loses Wi-Fi. You can review the [results and limitations](../docs/test-report.md)
or follow this guide to repeat the experiments.

## Files in this folder

The prototype runs independently of these experiment tools.

| File | Purpose |
| --- | --- |
| [telemetry.csv](telemetry.csv) | Lists message counts and JSON payload sizes for each MQTT benchmark run. |
| [sensor_trial.py](sensor_trial.py) | Records one minute of ESP32 readings, checks for gaps and saves the samples and benchmark counters. |
| [occupancy_replay.c](occupancy_replay.c) | Runs recorded readings through the firmware’s occupancy detector on the laptop. The capture script compiles it automatically. |
| [analyze_results.py](analyze_results.py) | Summarizes how often the detector reported occupied, vacant or unknown across complete, confirmed recordings. |
| [sensor_test_trial.py](sensor_test_trial.py) | Uses synthetic readings to check duplicate handling, incomplete recordings and detector behavior without hardware. |
| [wifi_interupt_test.py](wifi_interupt_test.py) | Creates a test reservation and briefly disconnects the ESP32 from Wi-Fi to check booking protection. |

## Explore the results without hardware

Run all commands from the repository root.

First, open [telemetry.csv](telemetry.csv) to see the message counts and
JSON payload sizes from three one-minute runs. Across those runs, the
broker acknowledged 900 periodic messages and 20 event-driven messages.
The counters exclude network headers and retransmissions.

You can also check the analysis code with Python 3 and a C compiler.
The tests use synthetic readings and leave the booking database untouched.

```bash
python3 -m unittest discover -s experiments -p 'sensor_test_*.py'
```

## Prepare the hardware

Use the [connected firmware](../firmware/README.md) with automatic Wi-Fi
and the [configured gateway](../gateway/README.md). Both experiment scripts
use the default database, `gateway/pod.db`. Close Minicom so the scripts
can use the serial port. Opening that port may reset the board.

1. Start the gateway in one terminal with `python3 gateway/start.py --grace-seconds 30`.
2. Wait for a fresh heartbeat with sensor health `OK`. Keep the laptop awake
   and the ESP32 in event mode.
3. In a second terminal, choose one experiment below. Replace
   `/dev/ttyUSB0` with the port reported when flashing. The commands use
   the sibling Zephyr environment with pySerial installed.

## Record one minute of sensor readings

With no active booking or booking due in the next two minutes, run the
following command. The capture also requires `mosquitto_sub` and a C compiler.

```bash
../zephyrproject/.venv/bin/python -u experiments/sensor_trial.py still --port /dev/ttyUSB0
```

Use `still` for quiet sitting, `typing` for desk work or `empty` for an
empty chair. When prompted, move into position within 15 seconds. Keep the
condition unchanged for one minute. Afterwards, confirm it only if it held
for the entire recording. Use `unlabelled` when you only need traffic totals.

During the capture, the ESP32 runs both reporting schedules on the same
connection. Periodic reporting sends raw readings every 200 ms when possible.
Event reporting sends the initial state, changes and ten-second heartbeats.
The device then returns to event mode.

Each capture has its own timestamped folder under `experiments/runs/`.

| File | Contents |
| --- | --- |
| `raw.jsonl` | Raw sensor messages received over MQTT |
| `samples.csv` | Distinct readings, detector outputs and the confirmed condition |
| `traffic.txt` | Firmware message and byte counters when captured successfully |

To summarize confirmed, complete captures on this laptop, run
`python3 experiments/analyze_results.py`. A fresh checkout contains no local runs.
The script summarizes sensor classifications separately from the published
MQTT totals in [telemetry.csv](telemetry.csv).

**One minute cannot verify the ten-minute vacancy timer.** For a longer
observation, note when someone sits down, leaves and returns independently
of the dashboard. Compare those times with the recorded reports. Count
uncertain readings separately from confirmed vacancy.

## Check booking protection during a Wi-Fi interruption

**This experiment creates a real one-minute reservation in the default
calendar and requests a Wi-Fi disconnect on the ESP32.** Run it only when
there are no active or upcoming reservations. Keep the laptop connected.

```bash
../zephyrproject/.venv/bin/python -u experiments/wifi_interupt_test.py --port /dev/ttyUSB0
```

First, wait for `READY`. Then leave the sensing area and keep it clear
until the script prints the final events. It waits up to 16 minutes for a
healthy vacancy heartbeat. If none arrives, it exits without booking.

Once vacancy is confirmed, the script schedules the reservation. It checks
that the gateway is waiting for arrival and that another healthy heartbeat
has arrived before requesting the disconnect.

Finally, check the console for a disconnect request and a new occupancy
announcement with the same boot ID. The expected booking sequence is
`WAITING_FOR_ARRIVAL → PROTECTED → COMPLETED`. If the interruption was
skipped or the board rebooted, the booking outcome alone cannot confirm
that the reconnect test worked.
