# ESP32 MQTT connection test

This standalone image sends a non-retained diagnostic message at QoS 1.
It runs once per boot and retries on errors. It does not sample the sensors.
Use a trusted private network. The MQTT connection is unencrypted.

Run `bash gateway/mqtt-demo.sh <laptop-ip>` from the repository root.
Keep that terminal open. The build reads the listener address and the
pod-01 key from the broker's local configuration directory. Rebuild if
the laptop address or key changes. Keep the build directory private,
including the generated header, binary and ELF.

From the Zephyr workspace, build and flash with Minicom closed.

```sh
source .venv/bin/activate
umask 077
west build -b doit_esp32_devkit_v1/esp32/procpu -d build_mqtt_test ../smart-pod-booking/firmware/mqtt_test
west flash -d build_mqtt_test
```

Before joining Wi-Fi on the board, start a subscriber on the laptop.
Replace the address with the one passed to the broker.

```sh
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo" \
  mosquitto_sub -h 192.168.0.108 -p 1884 -t pods/pod-01/diagnostics -v
```

Use Minicom at 115200 baud without capture. At the Zephyr prompt enter
`wifi connect --ssid "NETWORK" --key-mgmt 1 --passphrase "PASSWORD"`
for WPA2-Personal. Avoid sharing the command containing the password.

Check for both the matching PUBACK on the board and the mqtt_test JSON
message in the subscriber. Reset and reconnect to repeat. To return to
the sensing firmware, close Minicom and run `west flash -d build_detection`.
