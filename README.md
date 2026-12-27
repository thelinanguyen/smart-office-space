# Smart Pod Booking




Smart Pod Booking is a prototype that automatically frees a reserved office
pod when nobody arrives. An ESP32 estimates occupancy from motion and
distance readings. A local booking service on Ubuntu uses those reports
to check people in, release unused time, or keep a reservation when the
evidence is uncertain.

![alt text](dashboard.png)
![alt text](hardware.jpg)


[Watch the 2:13 lab replay](docs/smart-pod-demo.mp4) · [Run the live demo](docs/demo.md) · [Read the test report](docs/test-report.md)



## How it works

![PIR and ultrasonic sensors feed the ESP32, which drives the LEDs and publishes MQTT reports over Wi-Fi. On Ubuntu, the Python gateway and Flask dashboard share a SQLite database.](docs/system-architecture.svg)

In automatic mode the LEDs show physical occupancy. The dashboard also shows booking status,
so a pod can display a green LED while a reservation is still active.
Use the [BOOT button or serial shell](firmware/README.md#manual-led-test) to test individual colors without changing the sensor reports.
Steady yellow means the detector is uncertain. Blinking yellow signals a sensor fault.

1. **Sense movement.** An ESP32 running C firmware on Zephyr RTOS combines
   a PIR motion sensor with an HC-SR04 ultrasonic distance sensor. It tracks
   changes in distance so the chair can move between sessions. Three LEDs
   show the detector’s status.
2. **Report changes.** A separate firmware thread sends occupancy changes,
   sensor failures and ten-second heartbeats over Wi-Fi to a Mosquitto MQTT
   broker. The ESP32 keeps sampling if the connection drops.
3. **Manage bookings.** A Python gateway checks each report for freshness
   and continuity, then records readings and booking events in SQLite.
   A Flask dashboard lets users reserve the pod, cancel future bookings
   and see physical occupancy alongside calendar status.

[System architecture](docs/architecture.md)

### When does a booking get released?

Three timers govern booking releases.

| Timer | What it controls |
| --- | --- |
| **10 minutes of quiet** on the ESP32 | The detector confirms vacancy when the PIR signal stays low and distance readings remain stable. |
| **30 seconds from the booking start** on the gateway | The demo gives the occupant time to arrive. Healthy vacancy reports must cover the entire grace period, including a report at or after the deadline. |
| **11 minutes or one-third of the original booking, whichever is longer** | After check-in, one continuous quiet period of this length and confirmed vacancy release the remaining time. |

For a no-show release, the pod must already be confirmed vacant when the
booking starts. A reconnect starts a new observation interval, so reports
after the reconnect cannot establish what happened earlier. After check-in, the ten minutes needed
to confirm vacancy count toward the absence limit. A detected return resets
the timer. Separate breaks never add up.

## Experiment results

| Physical trial | Observed outcome |
| --- | --- |
| Empty pod throughout the grace period | The gateway released a three-minute booking 30.707 seconds after it began. |
| Checked-in occupant sat still and then stepped away | The booking remained checked in until the scheduled end. |
| Checked-in occupant left the pod and stayed away | With vacancy confirmed, the gateway automatically released the remaining booking time when the continuous absence reached the limit. |
| Missing ultrasonic echo | The dashboard showed a sensor fault and the gateway protected the booking. |
| Brief ESP32 Wi-Fi interruption during the grace period | The device reconnected without rebooting. The gateway protected the booking despite a fresh vacancy report. |

[Compare the release and reconnect timelines](docs/test-report.md#same-occupancy-different-decisions)

**Limitations.** These individual trials at one desk cannot establish an
accuracy rate. The sensors cannot identify the reservation holder, and a
person sitting very still at startup may remain undetected.

### MQTT benchmark

Across three paired one-minute trials, the broker acknowledged **900
periodic messages and 20 event-driven messages**. The device continued
sampling locally in both modes. The byte counts cover JSON payloads only
and exclude protocol overhead and retransmissions.

![Event mode used 97.78% fewer messages and 98.41% fewer JSON payload bytes across three paired trials.](docs/telemetry.svg)

[Measurement method](docs/test-report.md#communication-benchmark) · [Run totals](experiments/telemetry.csv)

## Run locally

### Try the calendar without hardware

From the repository root, create a Python environment and launch the
dashboard with a separate practice database.

```bash
cd gateway
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py --db practice.db
```

Open [the dashboard](http://127.0.0.1:5000/). Create a future reservation,
try an overlapping time, then cancel the original. Live readings and
automatic booking decisions require the gateway. Press Ctrl+C to stop the
practice dashboard before starting the full system.

### Run the full prototype

The lab setup uses a DOIT ESP32 DevKit V1 and an Ubuntu laptop. For a first
installation, follow the [wiring and setup guide](docs/hardware-setup.md),
prepare the [gateway environment](gateway/README.md), then configure the
[broker and connected firmware](firmware/README.md).

With the board and laptop configured, run from the repository root.

```bash
python3 gateway/start.py --grace-seconds 30
```

Open [the dashboard](http://127.0.0.1:5000/). Allow about a minute for PIR
warm-up. Use `--grace-seconds 300` for a five-minute arrival window. This
setting leaves the ESP32’s ten-minute vacancy timer unchanged. Press Ctrl+C
to stop the services started by the launcher.

Use a trusted lab network. MQTT traffic is unencrypted and the dashboard
is local to the laptop. The firmware embeds the broker address and device
key. Keep credentials, databases and firmware builds out of version control.

## Explore the code and tests

| Question | Entry point |
| --- | --- |
| How are sensors and LEDs connected to Zephyr? | [Sensor loop and GPIO handling](firmware/src/main.c) |
| How do readings become occupancy decisions? | [Detector](firmware/src/occupancy.c) |
| What prompts an MQTT message? | [Scheduler](firmware/src/communication/schedule.h) |
| Which measurements can the server trust? | [Gateway](gateway/mqtt_handler.py) |
| How do reservations change state? | [Booking engine](gateway/booking.py) |

## Limitations
A still occupant can remain unconfirmed, and the browser may show an old reading until its freshness timeout. The short demo demonstrates decisions under specific conditions. Repeated trials with independent timestamps would be needed for an accuracy estimate.