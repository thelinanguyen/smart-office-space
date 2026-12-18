# Smart Pod test report

## T03 · No arrival during the grace period

**Passed once on physical hardware, 18 December 2026.** The gateway released
reservation 3 after the deadline and left it released after later activity.
The test exercised one ESP32 DevKit V1 with PIR and ultrasonic sensing,
Zephyr, a local Mosquitto broker, the Ubuntu Python gateway and SQLite.
Times below are Helsinki local time (UTC+02). The database stores UTC.

### Procedure

1. Run event telemetry with 10-second heartbeats and the gateway with
   `--grace-seconds 30`. Schedule a three-minute booking 13 minutes ahead.
2. Leave the sensing area. Allow the firmware's ten-minute quiet period
   to finish before the booking starts. Keep the gateway and broker running.
3. Stay away through the deadline and the next heartbeat. Inspect the event
   history and accepted telemetry, then return and check the reservation again.

### Observations

| Local time | Observation |
| --- | --- |
| 14:55:51.028 | Reservation created |
| 15:06:54.580 | First confirmed VACANT, sequence 89, quiet time 600.148 s |
| 15:08:51.028 | Scheduled start |
| 15:08:51.741 | WAITING_FOR_ARRIVAL recorded |
| 15:09:21.028 | Grace deadline |
| 15:09:21.730 | VACANT heartbeat 104 received |
| 15:09:21.735 | RELEASED recorded |
| 15:11:51.028 | Original scheduled end |
| 15:13:01.072 | OCCUPIED reported after the scheduled end |

From sequences 89 through 104, all 16 reports showed VACANT and OK on one
boot with no sequence gaps. The largest receipt interval was 10.139 s,
below the 15 s evidence limit. The release occurred 30.707 s after the
scheduled start, leaving 149.293 s (82.9%) available for rebooking.
Actual reuse was not measured.

The 5.008 ms between the last receipt timestamp and the release timestamp
excludes sensor and network latency and does not measure transaction commit
time. The physical departure time was not independently recorded, so the
quiet counter cannot establish departure-to-detection latency.

### Recheck the local records

Run against the original lab database. Substitute the reservation ID and
time window for another run. The database and credentials stay outside Git.

```sql
SELECT start_utc, end_utc, state FROM booking_states WHERE id = 3;
SELECT occurred_utc, event FROM booking_events
WHERE reservation_id = 3 ORDER BY id;
SELECT received_utc, sequence, occupancy, sensor_health, quiet_ms
FROM telemetry WHERE received_utc BETWEEN '2026-12-18T13:06:54' AND '2026-12-18T13:09:22'
ORDER BY id;
```

## Automated coverage at Phase 6.4

From `gateway/`, `.venv/bin/python -m pytest -q` passed 54 tests including
11 simulated no-show scenarios. These include faults, restarts, delays,
missing messages, check-in protection and rebooking. One successful physical
run does not establish a false-release rate. Physical fault injection and
repeated trials with stationary occupants remain outstanding.

## Phases 6.5–6.6 · Local calendar and dashboard

On 18 December 2026 the Ubuntu dashboard showed a fresh occupied reading,
no current reservation and the released T03 reservation. The operator
confirmed that the browser rejected a conflicting booking. The local
booking history also shows cancellations for reservations 4 and 5.

To repeat, follow the dashboard instructions in [the gateway guide](../gateway/README.md).
Create a future meeting, try an overlapping time, then cancel the original
and check that the interval can be reused. Use a separate practice database
to avoid changing the demo calendar.

All 59 automated tests passed at this checkpoint, including five dashboard
cases covering form handling, status freshness and Helsinki time conversion.
The browser exercise did not test a network outage or an ESP32 restart.
