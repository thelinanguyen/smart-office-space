# Smart pod firmware

The standalone build prints sensor CSV over USB. The connected build runs
the same sensor and LED logic while a separate thread publishes MQTT. It
keeps the serial shell available for Wi-Fi commands and disables the CSV
stream. The [one-message test](mqtt_test/README.md) remains available.

## Connected build

Start the demo broker with the laptop's current Wi-Fi IPv4 address from
the repository root, unless it is already running.

```sh
bash gateway/mqtt-demo.sh 192.168.0.108
```

From the Zephyr workspace, build using the same networking configuration
as the one-message test. The broker address and device key come from
the broker's local configuration directory. Rebuild after changing either.
Keep the build folder private. It contains credentials. The connection
uses plain MQTT on a trusted local network.

```sh
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_mqtt ../smart-pod-booking/firmware -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf
west flash -d build_pod_mqtt
```

In a separate laptop terminal subscribe before connecting the ESP32.

```sh
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo" \
  mosquitto_sub -h 192.168.0.108 -p 1884 -t 'pods/pod-01/#' -v
```

Open Minicom on the flash port at 115200 baud without logging.
Enter `wifi connect --ssid "NETWORK" --key-mgmt 1 --passphrase "PASSWORD"`
for WPA2-Personal. The command can be visible on screen. Connect manually
after each reset. Sensor warm-up takes 60 seconds from boot.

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

Expect WAITING during warm-up, then CHECKING. Movement can establish
OCCUPIED. POSSIBLY_VACANT still protects occupancy. The vacancy timer
remains 10 minutes. A future booking service must verify fresh, healthy
evidence before releasing any reservation. Missing messages indicate
uncertainty.

## Offline build

From the Zephyr workspace, omit the extra configuration for CSV logging.

```sh
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_detection ../smart-pod-booking/firmware
west flash -d build_detection
```

From this firmware directory, run the occupancy tests without a board.

```sh
cc -std=c11 -Wall -Wextra -Werror -Isrc src/occupancy.c tests/test_occupancy.c -o /tmp/pod-test
/tmp/pod-test
```

## Compare telemetry strategies

After MQTT connects and the 60-second PIR warm-up ends, enter
`telemetry compare` at the Minicom prompt. Keep the subscriber on
`pods/pod-01/#`. Both strategies use the same live sensor stream for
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

Run the scheduler tests from the firmware directory.

```sh
cc -std=c11 -Wall -Wextra -Werror -Isrc tests/test_schedule.c -o /tmp/pod-schedule
/tmp/pod-schedule
```

## Optional automatic Wi-Fi association

For the Ubuntu checkout with the sibling zephyrproject workspace, first
configure the demo broker as above. Close Minicom and connect only the target
board. From the repository root run

```bash
bash firmware/install-wifi.sh
```

Enter the 2.4 GHz WPA2-Personal SSID and passphrase at the local prompts.
The script creates a private wifi.json next to broker.conf, builds into
build_pod_auto_wifi and asks before flashing. The profile uses hexadecimal
encoding, which is reversible. Protect it, the generated header, board and
build products as credentials. Never commit or distribute them.

On boot the publisher checks the Wi-Fi interface and requests association
when inactive or disconnected. It waits at least 15 seconds between attempts
and leaves an in-progress association and DHCP alone. A successful request
only means the driver accepted it. Verify with `wifi status`, `net iface`,
`telemetry` and a new heartbeat after reset without typing a connect command.
An intentional shell disconnect will also trigger another attempt.

The IP in broker.conf remains compiled into the firmware. After a network
change update the broker configuration and rebuild. For manual-only firmware,
move wifi.json out of the config directory and make a pristine connected
build as above. The original build_pod_mqtt directory is left intact.
