# ESP32 MQTT connection test

Use this standalone firmware to check Wi-Fi and MQTT without the sensors
or booking service. The ESP32 retries failed MQTT attempts every five
seconds and stops after the broker acknowledges one message.

## 1. Start the broker

Follow the [workspace setup](../../docs/hardware-setup.md#first-time-setup).
From the repository root, start the broker if needed. Replace
`192.168.0.108` in both laptop commands with your laptop's Wi-Fi IPv4 address.

```bash
bash gateway/mqtt-demo.sh 192.168.0.108
```

Leave this terminal open. The script's own test confirms the laptop can
reach the broker. The next steps test the ESP32.

## 2. Flash the test firmware

Close Minicom. In a second terminal, start in the Zephyr workspace.

```bash
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_mqtt_test \
  ../smart-pod-booking/firmware/mqtt_test
west flash -d build_mqtt_test
```

The build embeds the broker address and device key. Keep it private and
rebuild if either changes. Use a trusted network because MQTT is unencrypted.

## 3. Subscribe before joining Wi-Fi

Run this on the laptop first. The broker does not retain the test message.

```bash
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo" \
  mosquitto_sub -h 192.168.0.108 -p 1884 -t 'pods/pod-01/diagnostics' -v
```

In another terminal, open Minicom at 115200 baud on the USB port reported
by west. This image requires a manual Wi-Fi connection after each reset.
At the Zephyr prompt, enter your WPA2-Personal credentials with capture off.

```text
wifi connect --ssid "NETWORK" --key-mgmt 1 --passphrase "PASSWORD"
```

## Verify delivery

The board prints the broker's acknowledgement.

```text
MQTT PUBACK received. Test complete.
```

The laptop subscriber prints the topic and message.

```text
pods/pod-01/diagnostics {"device_id":"pod-01","event":"mqtt_test"}
```

If you missed the message, keep the subscriber open, reset the board and
reconnect Wi-Fi. For other issues, see [troubleshooting](../../docs/hardware-setup.md#troubleshooting).

To resume sensing, close Minicom and flash your [previous build](../README.md#choose-a-build)
from the Zephyr workspace. Use `west flash -d build_pod_auto_wifi` for the
regular dashboard if you used the installer, or `west flash -d build_detection`
for offline CSV readings.
