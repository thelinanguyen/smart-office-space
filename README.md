# Smart Office Space

**Smart Office Space** is a prototype that checks people in
automatically and frees unused time when nobody arrives or someone leaves
early. An ESP32 estimates occupancy at the desk. A Python service on an
Ubuntu laptop manages reservations.

My main motivation behind this project was quite simple: to explore and learn new tech stacks, and the best way (in my humble opinion) was to doing them. I also wanted to take this opportunity to step outside my comfort zone. At the beginning of this project, I had no previous experience with either Zephyr RTOS or the MQTT protocol, both of which would eventually become important parts of the system. 

I had an ESP32 starter kit containing several electronic components, including motion and distance sensors. Considering the available hardware, I decided to explore occupancy detection and how physical occupancy information could be used to improve the management of space reservations.


## User view

Reserve a slot, cancel a future booking and follow live updates.

[![User dashboard with live occupancy and the reservation calendar](dashboard_user.png)](dashboard_user.png)

### Reading the dashboard

First, check **Physical occupancy** to see what the sensors last reported.
The sensor health and time since the last update help us judge how recent
and reliable that reading is. For example, **Occupied — verifying vacancy**
means the detector previously confirmed occupancy and is now waiting to see
whether the quiet period lasts long enough to confirm vacancy.

Next, check **Booking now** to see whether the calendar has an active
reservation. The two panels can show different results. For example, a pod
can be **Vacant** and **Reserved** while the user still has time to arrive.
Similarly, **Occupied** and **Unreserved** can appear together when someone
uses the pod without a booking.

Below the status panels, the calendar lists reservations for the selected
date. Use **New reservation** to book a time slot and **Recent booking
activity** to review changes. Selecting another date changes the schedule
shown below. The two status panels, however, always refer to the present.

The dashboard refreshes every three seconds. If reports stop arriving,
the last reading may remain visible until it reaches the 30-second timeout.
The dashboard then shows **Offline**, which means the current occupancy
is unknown.


## Developer view

[![Developer dashboard with editable timers and ESP32 confirmation](dashboard_dev.png)](dashboard_dev.png)


**Vacancy confirmation** is a sensor decision. The PIR must stay low and
the measured distance must remain stable within the detector's tolerance.
**Early release** is a booking decision. It requires confirmed vacancy and
an absence lasting at least the longer of the configured minimum and
one-third of the original booking.

This settings can be adjusted in developer mode

## Components and architecture

![PIR and ultrasonic sensors feed an ESP32 that drives three LEDs and sends MQTT reports over Wi-Fi to an Ubuntu laptop. The Python gateway and Flask dashboard share SQLite.](docs/system-architecture.svg)


### Hardware

![Smart Space Booking prototype with ESP32, sensors and status LEDs](hardware.jpg)

| Component | Role |
| --- | --- |
| DOIT ESP32 DevKit V1 | Samples the sensors, estimates occupancy and drives the LEDs even if Wi-Fi drops. |
| PIR motion sensor | Detects movement and interrupts the quiet timer when motion resumes. |
| HC-SR04 ultrasonic sensor | Measures changes in distance toward the chair. The chair can move between sessions without recalibration. |
| Green, yellow and red LEDs | Show the local detector state. Each LED has a 220 Ω series resistor. |
| Ubuntu laptop | Hosts the MQTT broker, booking service, database and dashboard. |

[Wiring, ECHO voltage divider and GPIO map](docs/hardware-setup.md)

### Software

| Layer | What it does |
| --- | --- |
| [Firmware](firmware/README.md) · C and Zephyr RTOS | Filters distance readings, combines them with PIR activity and estimates occupancy. A separate thread handles MQTT. |
| [Messaging](firmware/src/communication/telemetry.c) · Wi-Fi and Mosquitto | Carries occupancy changes, sensor faults and a heartbeat every 10 seconds. |
| [Gateway](gateway/mqtt_handler.py) · Python and Paho MQTT | Checks report order, freshness and continuity before passing evidence to the [booking rules](gateway/booking.py). |
| [Storage](gateway/database.py) · SQLite | Stores sensor reports, reservations and a history of booking decisions. |
| [Dashboard](gateway/app.py) · Flask | Displays the calendar in Helsinki time and refreshes live status every three seconds. The gateway continues working when the browser closes. |

[More details of architecture](docs/architecture.md)

## Basic workflow

1. **Reserve a time.** The dashboard rejects overlapping bookings. At the scheduled start, the gateway checks for healthy occupancy reports.
2. **Check in or release a no-show.** Confirmed occupancy checks the booking in. A no-show release requires confirmed vacancy at the start and continuous healthy reports through the arrival grace period. A gap in that evidence protects the booking.
3. **Handle a break or early departure.** Once someone checks in, the gateway tracks continuous absence. A detected return resets the timer. If vacancy is confirmed and the absence is long enough, the remaining time becomes available.
4. **Finish the booking.** A reservation that stays active completes at its scheduled end, even if the sensors still detect someone.

In automatic mode, **green** means confirmed vacancy, **red** means occupied,
**steady yellow** means the detector is still checking, and **blinking yellow**
signals a sensor fault. A [manual LED test](firmware/README.md#manual-led-test)
changes only the lights. It cannot check anyone in or release a booking.

## How to run

### Try the calendar without hardware

On Ubuntu with Python 3.12 and `python3-venv` installed, run the following
commands from the repository root. The first two also prepare the gateway
for the hardware setup.

```bash
python3 -m venv gateway/.venv
gateway/.venv/bin/python -m pip install -r gateway/requirements.txt pytest
gateway/.venv/bin/python gateway/app.py --db gateway/practice.db
```

Open [the dashboard](http://127.0.0.1:5000/). Create a future reservation,
try an overlapping time, then cancel the original. This runs the calendar
alone, so live readings and automatic decisions are unavailable. Press
Ctrl+C before starting another dashboard on the same port.

### Run with the ESP32

For a configured board and laptop, run the launcher from the repository root.

```bash
python3 gateway/start.py
```

<details>
<summary>First-time setup for the board and laptop</summary>

1. Prepare the Python environment above. Follow the [hardware and workspace guide](docs/hardware-setup.md#first-time-setup)
   for wiring, Mosquitto installation and the Zephyr workspace.
2. Run `bash gateway/mqtt-demo.sh 192.168.0.108`, replacing the example
   address with the laptop's Wi-Fi IPv4 address. Leave the broker running.
3. Connect the ESP32 over USB and close Minicom. In another terminal at
   the repository root, run `bash firmware/install-wifi.sh`. Enter the
   2.4 GHz Wi-Fi credentials and confirm flashing the intended board.
   See the [connected build guide](firmware/README.md#connected-build)
   for the manual alternative.
4. Start the launcher using the command above. It reuses the running
   broker and can start it on later runs using the saved configuration.

</details>

Open [Pod 01](http://127.0.0.1:5000/). Allow about a minute for PIR warm-up,
then check for fresh reports and sensor health **OK**. The regular calendar
uses `gateway/pod.db`. Press Ctrl+C to stop the launcher. A broker you
started separately stays running until you stop it.

### Optional developer mode

Run `python3 gateway/start.py --developer` with the matching demo firmware
to rehearse check-in, no-show and early departure. Both tabs use **separate
test topics and a test calendar** (`gateway/quick-demo.db`). Selecting
the Normal preset keeps test bookings isolated.

<details>
<summary>Flash the developer firmware and start the test calendar</summary>

After the initial Wi-Fi setup, stop the regular launcher and close Minicom.
With the repository and Zephyr workspace in sibling directories, build and
flash the demo firmware once.

```bash
cd ../zephyrproject
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_quick_demo \
  ../smart-pod-booking/firmware -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf -DPOD_QUICK_DEMO=ON
west flash -d build_pod_quick_demo
cd ../smart-pod-booking
python3 gateway/start.py --developer
```

Open [Developer](http://127.0.0.1:5000/developer). Choose **Quick demo** or
enter custom values in seconds, click **Save timers** and wait for **ESP32
confirmed**. Switch to **User** to check sensor health and book a slot.
The [timer settings](gateway/timers.py) persist across restarts. You can
edit them between tests without flashing again.

To restore regular operation, stop the launcher, run
`west flash -d build_pod_auto_wifi` from the activated Zephyr workspace
if you used the Wi-Fi installer, then run `python3 gateway/start.py` from
the repository root.

</details>

## Tests and results

Run the gateway tests without hardware from the repository root.

```bash
(cd gateway && .venv/bin/python -m pytest -q)
```

See the [firmware host tests](firmware/README.md#run-tests-without-an-esp32)
and [gateway test instructions](gateway/README.md#tests-without-hardware) for additional checks.
The [automated booking scenarios](gateway/tests/test_quick_demo.py) use
simulated sensor reports to test early departure and return.

| Recorded lab trial | Result |
| --- | --- |
| Empty pod with continuous reports | The gateway released a three-minute booking 30.707 seconds after its start. |
| Wi-Fi interruption during the same grace period | The gateway kept the booking even though the pod reported vacancy after reconnecting. |
| Brief absence after check-in | The reservation stayed active through its scheduled end. |
| Disconnected ultrasonic sensor | The yellow LED blinked, the dashboard showed a sensor fault and the gateway protected the booking. |

Across three paired one-minute trials, the broker acknowledged **20
event-driven messages versus 900 periodic messages**. The ESP32 kept
sampling in both modes. JSON payload bytes fell by 98.41%, partly because
event messages carried fewer fields. The measurements exclude network
headers and retransmissions.

[Trial timelines and measurement method](docs/test-report.md) · [Benchmark chart](docs/telemetry.svg) · [Recorded totals](experiments/telemetry.csv)

## Limitations

- The sensors detect activity without identifying the person. Someone sitting very still at startup may remain undetected. Trials at one desk cannot establish an accuracy rate.
- Short demo timers increase the chance of mistaking a still occupant for an empty chair. The dashboard can show the last reading for up to 30 seconds before marking it stale.
- The dashboard runs locally and MQTT traffic is unencrypted. Use a trusted lab network and keep credentials, databases and firmware builds private.

[Demo video: Uploaded on Youtube, link available upon request]

This project was co-developed with GPT-6.3 Astra
