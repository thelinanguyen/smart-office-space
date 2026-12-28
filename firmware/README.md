# Smart Pod firmware

The DOIT ESP32 DevKit V1 runs C firmware on Zephyr RTOS. It combines PIR
motion and ultrasonic distance readings to estimate occupancy and drive
three status LEDs. In the connected build, a separate thread publishes
reports over MQTT so sensing can continue while the network is unavailable.
The [Ubuntu gateway](../gateway/README.md) uses those reports to make
booking decisions.

## Where to start reading

Follow a reading from the sensors to the broker in the table below.

| File | Role |
| --- | --- |
| [src/main.c](src/main.c) | Initializes the hardware, captures PIR pulses, reads distance and updates the LEDs. |
| [src/indicator.h](src/indicator.h) | Selects the external LED from the detector state or a temporary manual test. |
| [src/occupancy.c](src/occupancy.c) and [occupancy.h](src/occupancy.h) | Filter readings, track movement and decide when sustained quiet confirms vacancy. The header defines thresholds and states. |
| [src/communication/telemetry.c](src/communication/telemetry.c) and [telemetry.h](src/communication/telemetry.h) | Share the latest sensor snapshot with the publisher thread and format it as JSON. |
| [src/communication/schedule.h](src/communication/schedule.h) | Selects which state changes, diagnostics, heartbeats or raw readings to send. |
| [src/communication/transport.c](src/communication/transport.c) and [transport.h](src/communication/transport.h) | Connect to the MQTT broker, publish messages and wait for acknowledgements. |

### Configuration and tests

| File or folder | Purpose |
| --- | --- |
| [app.overlay](app.overlay) | Maps the sensors and LEDs to ESP32 pins in Zephyr’s devicetree. |
| [prj.conf](prj.conf) and [CMakeLists.txt](CMakeLists.txt) | Enable the base Zephyr features and select the source files for each build. |
| [mqtt.cmake](mqtt.cmake), [broker.h.in](broker.h.in) and [wifi.h.in](wifi.h.in) | Generate private configuration headers from local settings at build time. |
| [install-wifi.sh](install-wifi.sh) and [setup_wifi.py](setup_wifi.py) | Save a Wi-Fi profile, build the connected firmware and prompt before flashing. |
| [mqtt_test/](mqtt_test/README.md) | Contains a separate one-message connectivity test. The main connected build also uses this folder’s [network settings](mqtt_test/prj.conf). |
| [tests/](tests/) | Contains C tests for the occupancy detector, indicator and message scheduler that run on a laptop. |

## Choose a build

| Goal | Build directory | What to expect |
| --- | --- | --- |
| [Run the complete prototype](#connected-build) | `build_pod_auto_wifi` or `build_pod_mqtt` | Live sensors, LEDs, MQTT and a serial shell |
| [Film short bookings](../docs/demo.md) | `build_pod_quick_demo` | Adjustable timers, 20-second initial vacancy timing and separate demo MQTT topics |
| [Inspect sensor readings](#offline-build) | `build_detection` | Live sensors, LEDs and CSV output over USB |
| [Check the green LED](#quick-vacancy-led-check) | `build_led_check` | Simulated readings and a visible LED sequence |
| [Test only the broker connection](mqtt_test/README.md) | `build_mqtt_test` | One diagnostic message per boot, with retries on error |

First, follow the [hardware and workspace guide](../docs/hardware-setup.md).
The commands assume `smart-pod-booking/` and `zephyrproject/` are sibling
directories. Close Minicom before flashing. Each flash replaces the program
on the board, so keep the build directories separate.

## Connected build

From the repository root, start the broker unless it is already running.
Replace `192.168.0.108` throughout this guide with the laptop’s Wi-Fi IPv4
address. Leave the broker terminal open.

```bash
bash gateway/mqtt-demo.sh 192.168.0.108
```

Choose **one** of the following setup methods. Both embed the broker address
and device key in the firmware. If either changes, update the broker settings,
rebuild and flash again. Keep the profile, generated headers and build products
private. Use a trusted lab network because MQTT traffic is unencrypted.

### Optional automatic Wi-Fi association

For the usual demo setup, connect only the target board. In a second terminal
at the repository root, run the installer.

```bash
bash firmware/install-wifi.sh
```

Enter the 2.4 GHz WPA2-Personal network name and passphrase at the prompts.
The installer saves `wifi.json` beside `broker.conf` in the local
`smart-pod-demo` configuration directory. Its hexadecimal encoding is
reversible. The installer then builds into `build_pod_auto_wifi` and asks
before flashing.

After reset, the firmware automatically attempts to join Wi-Fi. It waits
at least 15 seconds between attempts and lets an existing connection or
address request finish. A manual disconnect also triggers another attempt.

### Build with west

For direct control over the build, start in the Zephyr workspace.

```bash
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_mqtt \
  ../smart-pod-booking/firmware -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf
west flash -d build_pod_mqtt
```

This build also enables automatic connection if `wifi.json` exists. To use
manual connection only, move the profile out of the configuration directory
and rebuild with `west build -p always` using the arguments above.

### Verify the connection

Open Minicom at 115200 baud on the USB port reported during flashing.
If the build has no saved profile, enter the following command at the
Zephyr prompt after each reset. Keep serial logging off because the
passphrase can appear on screen.

```text
wifi connect --ssid "NETWORK" --key-mgmt 1 --passphrase "PASSWORD"
```

Check `wifi status` for association, `net iface` for an IPv4 address and
`telemetry` for `MQTT online, mode event`. In a laptop terminal, verify
that fresh reports arrive.

```bash
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo" \
  mosquitto_sub -h 192.168.0.108 -p 1884 -t 'pods/pod-01/#' -v
```

## Messages

All topics below use the prefix `pods/pod-01/`. Messages are JSON,
QoS 1, non-retained. Each carries device_id, boot_id, sequence, occupancy,
sensor_health, uptime_ms (time of observation) and quiet_ms.

| Topic | When sent |
| --- | --- |
| occupancy | Initial snapshot on each connection and observed state changes |
| heartbeat | Every 10 seconds during a connection |
| diagnostics | Transitions into or out of FAILED |

The MQTT worker retries broker connections while Wi-Fi has an IPv4
address. It reads a single latest snapshot. Intermediate changes during
an outage or delayed acknowledgement can be skipped. If sensor updates
stop for more than 3.5 seconds, the worker reports WAITING with FAILED
health and preserves the last observation timestamp.

During the first 60 seconds, the PIR warms up and the detector reports
`WAITING`. It then enters `CHECKING`. Movement can establish `OCCUPIED`.
During a quiet period, `POSSIBLY_VACANT` means verification is still in
progress. The detector requires ten minutes of quiet to confirm `VACANT`.
The [gateway](../gateway/mqtt_handler.py) separately checks whether healthy
vacancy reports cover the booking’s arrival grace period.

## Offline build

From the Zephyr workspace, build without the networking configuration.

```bash
source .venv/bin/activate
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_detection ../smart-pod-booking/firmware
west flash -d build_detection
```

After warm-up, open the serial port at 115200 baud to inspect CSV readings.
This build does not publish to the dashboard. Flash the connected build
again before running a live booking demo.

## Manual LED test

After the startup color sequence, tap **BOOT** on the DOIT ESP32 DevKit V1.
Zephyr debounces this built-in button on GPIO0. No extra wiring is needed.
Use it while the board is running. Leave it released during reset and power-up.

| Action | External LED |
| --- | --- |
| First tap from automatic mode | Green |
| Second tap | Yellow |
| Third tap | Red |
| Fourth tap, or hold BOOT for at least one second | Resume automatic indication |

In a regular build, each color selection starts a five-minute timer. The current detector
state takes over again when it expires. Sensor failure cancels the test
and blinks yellow. The button works in the live connected and CSV builds.
The separate offline vacancy replay below ignores the button.

With connected firmware you can also use the Zephyr shell at 115200 baud.
Enter one command at a time at the `uart:~$` prompt.

| Command | Action |
| --- | --- |
| `podled green`, `podled yellow`, `podled red` | Select a test color for five minutes |
| `podled` | Show the selected mode and remaining test time |
| `podled auto` | Resume automatic indication |

The manual test changes only the external lights. The blue LED, physical
sensing, MQTT and calendar continue normally. For example, select green
while seated. The dashboard can still show Occupied and the gateway can
still check you in. Return to automatic mode to demonstrate live sensing.
The five minutes start at selection, independently of any booking.

For a filmed walk-in, use the [Quick demo build](../docs/demo.md).
By default a new vacancy confirmation ends the green override. If the
detector was already reporting vacancy at selection, it waits another
20 seconds to accept that reading. The override times out after 60 seconds
even if the area remains occupied.

Only this build accepts timer changes from the **Developer** tab. The MQTT
thread validates the [five-byte command](src/demo_timers.h) and puts the
latest request in a Zephyr message queue. The sensor loop applies it between
readings, then includes the effective values in its next report. Changing
vacancy resets the detector and scales the short and medium motion windows
to half and three quarters of that period, capped at 10 and 180 seconds.
The board keeps the values in RAM. The gateway restores them on reconnect.

## Quick vacancy LED check

Close Minicom. From the Zephyr workspace with the virtual environment active,
use a separate offline build. Have your normal firmware available to restore.

```sh
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_led_check ../smart-pod-booking/firmware -- -DPOD_LED_CHECK=ON
west flash -d build_led_check
```

The startup sequence flashes green, yellow and red. After a one-second dark
gap, expect red for two seconds, yellow for two seconds, then steady green.
The test feeds simulated motion and quiet readings through the detector,
advancing its clock in 200 ms steps. The final green checks the normal
`VACANT` and `OK` path at 600,000 ms of quiet. Live sensing and MQTT are
inactive. Reset repeats the test.

Restore the previous connected image with `west flash --no-rebuild -d build_pod_auto_wifi`
if that is your usual build directory.

## Compare telemetry strategies

After MQTT connects and the 60-second PIR warm-up ends, enter
`telemetry compare` at the Minicom prompt. Run this with no active booking. Raw
messages share the sequence counter with event messages, so the gateway
can see gaps during the comparison. Both strategies use the same stream for
60 seconds. The command reports totals in Minicom, then switches back
to event mode automatically. Losing the broker cancels the comparison.

| Shell command | Behavior |
| --- | --- |
| `telemetry` | Show the connection and selected mode |
| `telemetry event` | Default on reset. Publish snapshots, transitions, fault changes and heartbeats |
| `telemetry periodic` | Publish only the latest snapshot on `pods/pod-01/raw` every 200 ms |
| `telemetry compare` | Run both strategies together for one minute |

Raw JSON adds pir, pir_rise, distance_mm and ultrasonic_error. The sensor
can take longer than 200 ms between samples, so two raw messages can share
an observation timestamp. Each publish waits for a QoS 1 acknowledgement.
Late acknowledgements can cause missed slots. The count includes each
acknowledged publish once. In an uninterrupted stable minute, expect up
to 300 raw messages and six event messages (an initial snapshot plus five
heartbeats before the minute ends).

Compute the percentage reduction separately for counts and payload sizes
using `100 * (1 - event / periodic)`. JSON bytes exclude topic names,
MQTT headers, retransmissions and network overhead. Run each mode alone
with packet capture for independent bandwidth measurements. The combined
test shares one MQTT connection and cannot measure isolated network costs.

## Run tests without an ESP32

From the `firmware/` directory, compile and run the host checks with a C11 compiler.

```sh
cc -std=c11 -Wall -Wextra -Werror -Isrc src/occupancy.c tests/test_occupancy.c -o /tmp/pod-test
/tmp/pod-test

cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_schedule.c -o /tmp/pod-schedule
/tmp/pod-schedule

cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_indicator.c -o /tmp/pod-indicator
/tmp/pod-indicator

cc -std=c11 -Wall -Wextra -Werror -Isrc -DPOD_QUICK_DEMO=1 src/occupancy.c tests/test_quick_demo.c -o /tmp/pod-quick-test
/tmp/pod-quick-test
```
