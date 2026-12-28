# Film three bookings with Quick demo

**Tap BOOT once while the board is running to light green immediately.**
The light lets you leave the shot. The dashboard still reports the sensor
readings. Start the scene when the dashboard shows **Vacant · Sensor OK**.
You can schedule a meeting about two minutes ahead.

## One-time setup for a recording session

1. Close Minicom and stop the previous dashboard launcher with Ctrl+C.
   If you started `mqtt-demo.sh` separately, stop it too so the launcher
   can update the broker's topic permissions.
   Use the [configured workspace](hardware-setup.md) and saved Wi-Fi
   profile. From the Zephyr workspace, build once and flash the board.

   ```bash
   cd ~/smart-pod-project/zephyrproject
   source .venv/bin/activate
   umask 077
   west build -b doit_esp32_devkit_v1/esp32/procpu -d build_pod_quick_demo \
     ../smart-pod-booking/firmware -- -DEXTRA_CONF_FILE=mqtt_test/prj.conf -DPOD_QUICK_DEMO=ON
   west flash -d build_pod_quick_demo
   ```

2. Start the matching gateway in a laptop terminal. Leave this terminal running.

   ```bash
   cd ~/smart-pod-project/smart-pod-booking
   python3 gateway/start.py --developer
   ```

3. Open [Developer](http://127.0.0.1:5000/developer), choose **Quick demo**,
   click **Save timers** and wait for **ESP32 confirmed**. Switch to **User**
   to book. Allow the initial 60-second PIR warm-up once per boot. Wait for
   sensor health OK and leave the board powered throughout.

## Adjust timers between takes

The **User** and **Developer** tabs share the test calendar. Switching tabs
keeps your settings. Select either preset to fill the form, edit any value
in whole seconds, then click **Save timers**. **Reset edits** restores the
last values loaded into the form. You can change timings without flashing again.

| Setting | Normal preset | Quick demo preset | Custom range |
| --- | --- | --- | --- |
| Green on a BOOT tap from automatic | Immediate | Immediate | Fixed |
| Vacancy confirmation | 600 s | 20 s | 5–3600 s |
| No-show grace | 30 s | 30 s | 1–3600 s |
| Minimum absence | 660 s | 60 s | 1–86400 s |
| Manual green timeout | 300 s | 60 s | 1–3600 s |
| Return to automatic | Timeout only | Confirmed vacancy or timeout | Either policy |

Changes apply to active test bookings too. Set the timers **before** booking.
Changing the vacancy duration clears the sensor history and restarts the
quiet timer. Changing any ESP32 setting cancels a current green override.
The sensor fault indication always takes priority. The two examples in the
table use movement history windows of 180 s and 15 s respectively.

The gateway saves the settings in `gateway/quick-demo.db` and uses them again
on restart. The ESP32 starts with Quick demo after reset. The gateway sends
the saved values again if needed. **ESP32 confirmed** means a fresh device
report matches the saved vacancy and green settings. Check the **User** tab
separately for sensor health. If confirmation stalls, check that the new
demo firmware is flashed and restart the launcher with the old broker stopped.

The Normal preset reproduces regular timer values on the isolated test calendar.
The board continues publishing on `pods/pod-01/demo/`. To use the regular
calendar again, follow [Return to normal](#return-to-normal).

## Before each take

Book the slot, start recording, tap **BOOT** once from automatic mode and
step out of sensor range. You can also type `podled green` in Minicom.
Leave BOOT released during reset. If you have been testing other colors,
hold BOOT for a second to resume automatic mode before tapping it.

With Quick demo selected the LED lights green right away. During setup, the dashboard may still show
Occupied. After 20 seconds of low PIR and stable distance, the ESP32 can
confirm vacancy. A new healthy vacancy confirmation hands control back
to the detector immediately. If the pod was already vacant at the tap,
the firmware waits for another full quiet interval before accepting that
reading. Manual green also ends after 60 seconds, on sensor failure or on `podled auto`.
You can walk back in without touching the button again.

If the light is already green in automatic mode and the dashboard says
Vacant with fresh OK reports, leave the desk undisturbed. No tap is needed.
A phone on a tripod can capture the LEDs without triggering the PIR.

## Suggested takes

You can create all three reservations in advance. Move these example
Helsinki times together to suit your recording session.

| Start | Duration | Action | Expected booking events |
| --- | --- | --- | --- |
| 14:00 | 1 min | Walk in about five seconds after the start. Sit and type through the end. | Waiting for arrival → Checked in → Completed |
| 14:03 | 2 min | Leave just after 14:01 and stay out. Confirm healthy vacancy before 14:03. | Waiting for arrival → Released after the first qualifying report at or after 14:03:30 |
| 14:06 | 3 min | Walk in after the start, work until Checked in, then leave around 14:06:30. Keep the area quiet. | Checked in → Released around 14:07:30 or shortly afterwards |

Show the schedule row or recent activity so viewers can distinguish Released
from Completed. During early departure, allow the sensor to turn green
itself. The same 20 seconds count toward the absence timer.

If a no-show becomes Protected, check that vacancy began before the booking
and that healthy reports continued without a reconnect. Green alone cannot
trigger release. Motion, unstable echoes and the PIR's high period can all
delay vacancy. For the recording, keep the Quick demo banner visible or
caption the shortened timings.

Early release requires the longer of the minimum absence and one-third of the
original booking length. For a six-minute booking, even a one-minute minimum
requires two minutes away. A shorter quiet period makes a still occupant
easier to mistake for an empty chair. Use these settings only for filming.

## Return to normal

Stop the demo launcher with Ctrl+C and close Minicom. Restore your saved
connected build and launch the regular calendar. Reload the browser.

```bash
cd ~/smart-pod-project/zephyrproject
source .venv/bin/activate
west flash -d build_pod_auto_wifi
cd ../smart-pod-booking
python3 gateway/start.py
```
