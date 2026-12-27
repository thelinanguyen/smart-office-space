# Lab hardware and pin map

The prototype uses the DOIT ESP32 DevKit V1. Match the GPIO numbers on
the board to [the Zephyr overlay](../firmware/app.overlay). The ESP32
stays connected over USB for power, flashing and optional serial inspection.
Sensor reports travel over Wi-Fi.

![alt text](../hardware.jpg)

| Device | ESP32 pin | Connection in this prototype |
| --- | --- | --- |
| PIR output | GPIO27 | Digital input with rising-edge capture |
| HC-SR04 TRIG | GPIO25 | Trigger output |
| HC-SR04 ECHO | GPIO26 | Input through the existing voltage divider |
| Green LED | GPIO32 | 220 Ω in series, cathode to ground |
| Red LED | GPIO33 | 220 Ω in series, cathode to ground |
| Yellow LED | GPIO14 | 220 Ω in series, cathode to ground |

This table records the signal assignments. Check the actual module pin
labels and supply requirements before wiring. Power down before rewiring.
Keep a common ground and the ECHO voltage divider in place. Do not feed a
5 V echo directly into GPIO26. The exact divider resistor pair was not
recorded in this project.

## Placement

The ultrasonic sensor sits on the desk facing the chair. Keep the beam clear
of laptop edges and nearby objects. The detector measures changes in range,
so it does not need a calibrated empty-chair position. A chair adjustment
or someone passing through the beam can still cause motion.

## First minute after power-up

The external LEDs cycle green, yellow and red for one second each during
startup. The PIR warm-up lasts roughly 60 seconds. Then the board applies
these indications in priority order.

| LED | Firmware observation |
| --- | --- |
| Blinking yellow | Sensor failure |
| Red | OCCUPIED |
| Green | Healthy VACANT |
| Steady yellow | Other states, including CHECKING and POSSIBLY_VACANT |

The LEDs show the detector state. They do not indicate whether the calendar
slot is reserved. The dashboard can show Offline while these LEDs continue
to work because the ESP32 processes readings locally.

## Test a color while seated

Once the startup sequence finishes, tap **BOOT** to cycle through green,
yellow, red and automatic mode. Hold BOOT for one second to cancel.
A selected color lasts up to five minutes. Sensor failure cancels it.
Use the [manual LED commands](../firmware/README.md#manual-led-test)
for direct selection or to check the remaining time. Manual colors give
no information about actual vacancy or reservation status.

## First-time setup

The lab build used Zephyr v4.5.0, Zephyr SDK 1.0.1 with the ESP32 Xtensa
toolchain, west 1.5.0 and Python 3.12. The gateway and Zephyr use separate
virtual environments. The automatic installer expects this layout.

```text
smart-pod-project/
├── smart-pod-booking/       # this repository
│   ├── firmware/
│   └── gateway/
└── zephyrproject/           # west workspace
    ├── .venv/
    ├── modules/
    └── zephyr/
```

On Ubuntu, install the laptop packages if missing.

```bash
sudo apt install python3-venv build-essential mosquitto mosquitto-clients openssl sqlite3 minicom
```

This guide assumes a working Zephyr workspace. From its root, activate
`.venv` and use `west topdir` to confirm the workspace. If the Espressif
Wi-Fi libraries are missing, run `west blobs fetch hal_espressif` there.
Use the serial device reported by the flashing tool. Its USB number can
change after reconnecting the board.

### Bring the parts online

1. Install the gateway dependencies from [the Ubuntu guide](../gateway/README.md).
   The broker script also needs Mosquitto, its client tools and OpenSSL.
2. Run `bash gateway/mqtt-demo.sh <laptop-Wi-Fi-IPv4>` from the repository root,
   substituting the current private Wi-Fi address. Wait for the broker test
   to pass and leave it running during setup.
3. With the Zephyr environment and ESP32 toolchain installed, follow the
   [firmware guide](../firmware/README.md). The optional installer assumes
   the directory layout above. For automatic Wi-Fi, run
   `bash firmware/install-wifi.sh` from the repository root, enter the
   network details at the local prompts and confirm flashing the intended board.
4. Run `python3 gateway/start.py` from the repository root in another terminal.
   The launcher reuses the running broker. On later starts it can start a
   stopped broker using the saved configuration.

Keep the firmware build, locally saved credentials and database private.
Use the serial console at 115200 baud for `wifi status`, `net iface` and
`telemetry`. Close Minicom before running a serial experiment or flashing.

## Troubleshooting

| Symptom | First check |
| --- | --- |
| USB device missing | Run `ls /dev/ttyUSB*` after plugging in. Close other serial programs before flashing. |
| MQTT connection refused | Check that the broker is running on the laptop Wi-Fi address and port 1884. If the address changed, update the broker and rebuild the firmware. |
| Dashboard port already in use | Check for the old launcher or Flask terminal. Stop that process with Ctrl+C before starting another instance. |
| Yellow for the first minute | Wait for PIR warm-up. Check the latest report and sensor health. |
| Green disappears on approach | PIR activity can clear vacancy immediately. Observe from outside the sensing area or run the [offline LED check](../firmware/README.md#quick-vacancy-led-check). |
| Green stays on with no new reports | Check whether the board is still running the offline LED test. Restore the connected image before diagnosing Wi-Fi. |
