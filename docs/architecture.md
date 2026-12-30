# Smart Pod system architecture

The diagram shows how the pod hardware on the left works with the Ubuntu
laptop on the right. 

[![The ESP32 reads both sensors, drives the LEDs and publishes reports over Wi-Fi. On Ubuntu, the Python gateway and Flask dashboard share SQLite.](system-architecture.svg)](system-architecture.svg)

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

