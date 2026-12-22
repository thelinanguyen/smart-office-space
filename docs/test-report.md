# Smart Pod test report

The system was tested if it could free an unused pod without cutting
short a valid booking. How much data the ESP32 sent
when it reported changes instead of sending every sensor reading was also measured.

Across the trials, **the system released an unused booking, kept a booking
during a short absence, and protected reservations when a sensor failed
or Wi-Fi disconnected**.

Physical tests at one desk were ran from 17 to 20 December 2026 using
an ESP32, a PIR motion sensor, an ultrasonic distance sensor and an Ubuntu
laptop. The [captioned replay](smart-pod-demo.mp4) reconstructs five
bookings from recorded sensor reports and calendar events.

## Occupancy and booking behavior

| What were tested | What were observed |
| --- | --- |
| Someone arrived during the booking | The gateway checked in the booking about 17 seconds after its scheduled start, when the ESP32 confirmed occupancy. |
| Someone was already seated at the start | The gateway checked in the booking and completed it once at the scheduled end, even though the pod was still occupied. |
| A checked-in occupant sat still and briefly left the desk | The booking remained active for all five minutes. Of 36 reports, 22 indicated possible vacancy, but none confirmed vacancy. |
| Someone sat still after the ESP32 restarted | The detector remained in Checking for about five minutes. It confirmed occupancy after deliberate movement. |
| A user created overlapping reservations | The dashboard rejected the conflicting booking. I also confirmed that cancellations appeared in the booking history. |

### Same occupancy, different decisions

In two trials, the ESP32 reported a vacant pod with healthy sensors.
The difference was whether the gateway could verify vacancy throughout
the **30-second arrival grace period**.

| When | Stable Wi-Fi | Wi-Fi interrupted |
| --- | --- | --- |
| Before the booking | The ESP32 confirmed vacancy after ten quiet minutes. | The ESP32 also confirmed vacancy before the start. |
| During the grace period | Regular reports continued without a gap. | I disconnected Wi-Fi about six seconds after the start. The ESP32 reconnected without rebooting. |
| At the decision | The gateway released the booking 30.707 seconds after the start. | The gateway kept the booking until its scheduled end. |

The reconnect was easy to miss. The reports immediately before and after
it were only 5.868 seconds apart, and their sequence numbers were consecutive.
However, the first report after reconnection announced a new session.
The gateway therefore restarted its vacancy check about 12 seconds into
the booking. It could no longer verify the full grace period.

In the uninterrupted trial, roughly 149 seconds of the three-minute slot
became available for another booking. I did not measure whether anyone
used that time.

## Hardware faults and recovery

- **Disconnected ultrasonic sensor.** With the echo wire disconnected at
  startup, the ESP32 reported a fault about 3.6 seconds after sensing began.
  The yellow LED blinked, the dashboard showed Sensor fault and the gateway
  kept the booking. After I restored the connection and restarted the
  board, sensor health returned to OK.
- **Power loss.** When I unplugged the ESP32, the dashboard eventually
  marked the last report as stale. After power returned, the board rejoined
  Wi-Fi and resumed reporting without a manual connection command.
- **Green vacancy LED.** I fed simulated movement followed by ten minutes
  of simulated quiet into the detector on the ESP32. The physical green LED
  came on and stayed on. I separately recorded confirmed vacancy with
  real sensors, but did not observe the LED during that same live trial.

## Communication benchmark

I compared two reporting methods side by side over three one-minute runs.
Periodic mode scheduled a raw report every 200 milliseconds. Event mode
sent an initial update, reported changes and sent a heartbeat every ten
seconds. Both methods used the same sensor readings and MQTT connection.

| Total across three runs | Periodic | Event-driven | Reduction |
| --- | ---: | ---: | ---: |
| Messages acknowledged by the broker | 900 | 20 | 97.78% |
| JSON payload bytes | 188,929 | 3,004 | 98.41% |

![Comparison of acknowledged messages and JSON payload sizes across three one-minute runs](telemetry.svg)

Event messages also carried fewer fields, which helped reduce the byte
count. The [recorded totals for each run](../experiments/telemetry.csv)
exclude network headers and retransmissions. I did not measure total
Wi-Fi traffic or battery use.

## Automated checks

Both C test suites, 69 gateway tests, six experiment checks and three
local integration tests passed. These checks covered sensor filtering,
message scheduling, booking conflicts, duplicate messages, missing reports,
simulated device restarts and recovery after a broker interruption.

The connected firmware also compiled with a temporary Wi-Fi profile and
the offline LED check disabled. This build check covered compilation only.

## What remains uncertain

The trials show how one prototype behaved at a single desk. The longest
quiet period in the five-minute booking was about two minutes, well short
of the ten minutes needed to confirm vacancy. I therefore cannot estimate
how often someone sitting still for longer might be mistaken for an empty
chair. The sensors also cannot identify the occupant or reliably distinguish
a person from an object. Measuring accuracy would require repeated trials
with independently recorded arrival and departure times.
