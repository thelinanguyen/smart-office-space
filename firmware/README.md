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
