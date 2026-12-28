# Smart Space Booking firmware

The DOIT ESP32 DevKit V1 runs C firmware on Zephyr RTOS. It combines PIR
motion and ultrasonic distance readings to estimate occupancy and drive three
LEDs. A separate thread sends reports over MQTT, so sensing continues if
Wi-Fi drops. The [Python gateway](../gateway/README.md) makes booking decisions.

## Choose a build

| Goal | Build directory |
| --- | --- |
| [Run the regular dashboard](#connected-build) | `build_pod_auto_wifi` or `build_pod_mqtt` |
| [Adjust timers for a demo](#developer-mode) | `build_pod_quick_demo` |
| [Inspect live sensor readings over USB](#offline-build) | `build_detection` |
| [Check the LEDs with simulated readings](#quick-vacancy-led-check) | `build_led_check` |
| [Send one MQTT test message](mqtt_test/README.md) | `build_mqtt_test` |

Start with the [wiring and workspace guide](../docs/hardware-setup.md).
The commands assume `smart-pod-booking/` and `zephyrproject/` are sibling
directories. **Close Minicom before flashing.** Each flash replaces the
program on the board. Keep the build directories separate so you can switch back.

## Connected build

### 1. Start the broker

From the repository root, run the following command unless the broker is
already running. Replace `192.168.0.108` throughout with the laptop's Wi-Fi
IPv4 address. Leave this terminal open.

```bash
bash gateway/mqtt-demo.sh 192.168.0.108
```

Use a trusted lab network. MQTT is unencrypted. The build embeds the broker
address and device key. If either changes, rebuild and flash again. Keep
credentials, generated headers and firmware images private.

### 2. Build and flash

For automatic Wi-Fi, connect only the target board. In a second terminal
at the repository root, run the installer.

```bash
bash firmware/install-wifi.sh
```

Enter the 2.4 GHz WPA2-Personal credentials when prompted. The installer
saves a reversible profile in `wifi.json` beside `broker.conf`, builds
`build_pod_auto_wifi` and asks before flashing. The ESP32 rejoins Wi-Fi on boot.

<details>
<summary>Alternative · Build the connected firmware with west</summary>

Start in the Zephyr workspace. This build also uses `wifi.json` if present.

```bash
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_mqtt \
  ../smart-pod-booking/firmware -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf
west flash -d build_pod_mqtt
```

Without a saved profile, open Minicom at 115200 baud on the USB port
reported by west. Enter this at the Zephyr prompt after each reset.
Keep serial capture off because the password can appear on screen.

```text
wifi connect --ssid "NETWORK" --key-mgmt 1 --passphrase "PASSWORD"
```

</details>

### 3. Verify the connection

With the [gateway environment](../gateway/README.md#set-up-the-python-environment)
ready, run this from the repository root.

```bash
python3 gateway/start.py
```

Open [Pod 01](http://127.0.0.1:5000/). Expect about 60 seconds of PIR warm-up,
then check for fresh reports and sensor health **OK**.

If reports are missing, use the Zephyr shell at 115200 baud.

| Command | Expected result |
| --- | --- |
| `wifi status` | `COMPLETED` on your network |
| `net iface` | An IPv4 address on the Wi-Fi interface |
| `telemetry` | `MQTT online, mode event` |

To inspect messages directly, run this on the laptop.

```bash
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo" \
  mosquitto_sub -h 192.168.0.108 -p 1884 -t 'pods/pod-01/#' -v
```

## Developer mode

Use the [developer setup](../README.md#optional-developer-mode) to flash
`build_pod_quick_demo` and start `python3 gateway/start.py --developer`.
This pairs the board with a separate test calendar and MQTT topics.

Choose a preset or edit the timers in **Developer**, save, then wait for
**ESP32 confirmed**. Check sensor health in **User** before booking.

| ESP32 setting | Normal | Quick demo |
| --- | --- | --- |
| Quiet time to confirm vacancy | 10 min | 20 s |
| Manual green ends | After 5 min | On new confirmed vacancy or after 60 s |

The board starts with Quick demo settings. The gateway restores saved values
over MQTT after reconnecting. Changing the vacancy duration clears the
detector's history. The gateway handles [no-show grace and minimum absence](../README.md#how-long-does-the-system-wait)
separately.

## Manual LED test

In automatic mode, green means confirmed vacancy, red means occupied,
steady yellow means uncertain and blinking yellow signals a sensor fault.

After startup, tap **BOOT** to cycle through **green → yellow → red → automatic**.
Hold for one second to resume automatic control. Leave BOOT released during
reset. This works with live sensors in both connected and offline builds.

Connected builds also accept these commands at the Zephyr prompt.

| Command | Action |
| --- | --- |
| `podled green`, `podled yellow`, `podled red` | Select a color |
| `podled` | Show the current mode and time remaining |
| `podled auto` | Resume automatic control |

A manual color lasts up to five minutes by default. Developer mode can
change the green timeout. A sensor failure cancels the override.
**Manual green only changes the light.** If you stay seated, the gateway
can still check you in.

## Offline build

From the Zephyr workspace, build the live sensor firmware without MQTT.

```bash
source .venv/bin/activate
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_detection \
  ../smart-pod-booking/firmware
west flash -d build_detection
```

After warm-up, open the serial port at 115200 baud for CSV readings.
Watch `quiet_ms` increase while the PIR stays low and distance stays stable.

## Quick vacancy LED check

From the Zephyr workspace, flash the simulated test.

```bash
source .venv/bin/activate
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_led_check \
  ../smart-pod-booking/firmware -- -DPOD_LED_CHECK=ON
west flash -d build_led_check
```

After the startup colors, expect **dark for 1 s → red for 2 s → yellow for
2 s → steady green**. The test advances the detector's clock through ten
minutes of simulated quiet. Live readings, BOOT color control and MQTT are
inactive. Reset to repeat.

To restore the dashboard after either offline test, flash the connected
image you used earlier, for example `west flash -d build_pod_auto_wifi`.

## Messages

The default event mode publishes non-retained JSON at QoS 1 under
`pods/pod-01/` or, in developer mode, `pods/pod-01/demo/`.

| Topic suffix | When sent |
| --- | --- |
| `occupancy` | On connection, state changes and applied device timer changes |
| `heartbeat` | Every 10 seconds |
| `diagnostics` | When sensor health enters or leaves `FAILED` |

Reports include the device and boot IDs, sequence number, occupancy,
sensor health, uptime and quiet time. The publisher keeps only the latest
snapshot. A reconnect can skip intermediate changes. If sensing stalls for
over 3.5 seconds, the publisher reports `WAITING` and `FAILED` with the last
observation timestamp.

## Compare telemetry strategies

After warm-up and MQTT connection, run these commands in the Zephyr shell
**between bookings**. Raw messages share the sequence counter with event
reports, so the gateway can see gaps.

| Command | Behavior |
| --- | --- |
| `telemetry event` | Restore normal event reporting |
| `telemetry periodic` | Schedule a raw reading every 200 ms |
| `telemetry compare` | Run both for 60 seconds, print totals and return to event mode |

The comparison counts broker acknowledgements and JSON payload bytes.
Slow acknowledgements can cause missed slots. A disconnect cancels the
comparison. See the [benchmark and measurement limits](../docs/test-report.md#communication-benchmark).

## Run tests without an ESP32

From `firmware/`, compile and run all four suites with a C11 compiler.

```bash
out=$(mktemp -d)
cc -std=c11 -Wall -Wextra -Werror -Isrc src/occupancy.c tests/test_occupancy.c -o "$out/occupancy"
"$out/occupancy"

cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_schedule.c -o "$out/schedule"
"$out/schedule"

cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_indicator.c -o "$out/indicator"
"$out/indicator"

cc -std=c11 -Wall -Wextra -Werror -Isrc -DPOD_QUICK_DEMO=1 \
  src/occupancy.c tests/test_quick_demo.c -o "$out/demo"
"$out/demo"
```

## Code map

| Start here | What to look for |
| --- | --- |
| [app.overlay](app.overlay) and [main.c](src/main.c) | Pin assignments, PIR interrupts, sensor loop and LED updates |
| [occupancy.c](src/occupancy.c) and [occupancy.h](src/occupancy.h) | Filtering, motion thresholds and vacancy confirmation |
| [indicator.h](src/indicator.h) | Automatic colors, BOOT handling and manual overrides |
| [telemetry.c](src/communication/telemetry.c) and [schedule.h](src/communication/schedule.h) | Sensor snapshots, JSON and publishing intervals |
| [transport.c](src/communication/transport.c) and [demo_timers.h](src/demo_timers.h) | MQTT connection, acknowledgements and developer timer commands |
| [CMakeLists.txt](CMakeLists.txt) and [mqtt.cmake](mqtt.cmake) | Build options and private configuration headers |
