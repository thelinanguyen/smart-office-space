#!/usr/bin/env bash
# One-time interactive setup on the development laptop.
set -euo pipefail
umask 077
firmware=$(cd "$(dirname "$0")" && pwd)
cd "$firmware/../../zephyrproject"
source .venv/bin/activate
python "$firmware/setup_wifi.py"
west build -p always -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_auto_wifi \
  "$firmware" -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf
echo "Check that the intended ESP32 is the only board connected and Minicom is closed."
read -r -p "Flash this board now? [y/N] " choice
if [[ "$choice" == y || "$choice" == Y ]]; then
    west flash -d build_pod_auto_wifi
fi
