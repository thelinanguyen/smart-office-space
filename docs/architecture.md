# Smart Pod system architecture

The diagram shows how the pod hardware on the left works with the Ubuntu
laptop on the right. Follow the arrows from the sensors to see how a
physical change in the pod reaches the dashboard.

[![The ESP32 reads both sensors, drives the LEDs and publishes reports over Wi-Fi. On Ubuntu, the Python gateway and Flask dashboard share SQLite.](system-architecture.svg)](system-architecture.svg)

[Open the full-size diagram](system-architecture.svg)

First, the PIR sensor detects motion, while the HC-SR04 ultrasonic sensor
measures distance. The ESP32 runs Zephyr RTOS and combines both readings
to estimate whether someone is in the pod.

From the ESP32, the arrows follow two paths. The downward arrow leads to
the local LEDs. Green indicates confirmed vacancy, red indicates occupancy,
and steady yellow means the detector is still evaluating the readings.
Blinking yellow signals a sensor fault. Because the ESP32 controls the LEDs
directly, they continue to work even if Wi-Fi disconnects.

Meanwhile, a separate thread on the ESP32 sends occupancy updates, sensor
diagnostics and periodic heartbeats over Wi-Fi. On the laptop, the Mosquitto
MQTT broker forwards these messages to the Python gateway. The gateway
checks whether the reports are recent and consistent, applies the booking
rules and stores sensor reports and booking events in SQLite.

Finally, the Flask application reads from the same database to display the
pod status and calendar in a web browser. The two-way arrows show that users
can also create and cancel reservations through the dashboard. Closing the
browser leaves the gateway running, so it can still manage bookings.

## Timers

| Time | Owner | Meaning |
| --- | --- | --- |
| 10 min | ESP32 | Minimum quiet interval for vacancy confirmation |
| 10 s | ESP32 | Target spacing between event-mode heartbeats |
| Less than 15 s | Gateway | Maximum permitted gap between reports extending the same vacancy interval |
| 30 s of silence | Gateway | Invalidate the current occupancy reading |
| 30 s after booking start | Calendar | Default deadline for arrival in the demo, configurable independently of silence detection |
| 3 s | Browser | Refresh interval for the dashboard |

## Reading the dashboard

![Smart Pod dashboard with physical occupancy, booking status and the reservation calendar](dashboard(sensor_on).png)

First, check **Physical occupancy** to see what the sensors last reported.
The sensor health and time since the last update help you judge how recent
and reliable that reading is. For example, **Occupied — verifying vacancy**
means the detector previously confirmed occupancy and is now waiting to see
whether the quiet period lasts long enough to confirm vacancy.

Next, check **Booking now** to see whether the calendar has an active
reservation. The two panels can show different results. For example, a pod
can be **Vacant** and **Reserved** while the user still has time to arrive.
Similarly, **Occupied** and **Unreserved** can appear together when someone
uses the pod without a booking.

Below the status panels, the calendar lists reservations for the selected
date. Use **New reservation** to book a time slot and **Recent booking
activity** to review changes. Selecting another date changes the schedule
shown below. The two status panels, however, always refer to the present.

The dashboard refreshes every three seconds. If reports stop arriving,
the last reading may remain visible until it reaches the 30-second timeout.
The dashboard then shows **Offline**, which means the current occupancy
is unknown.
