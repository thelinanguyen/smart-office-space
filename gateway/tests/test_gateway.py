"""Check how simulated MQTT messages affect occupancy and bookings.

Feed reports directly to the gateway to exercise replay rejection,
timeouts, restarts and the evidence required to release a no-show.
These tests run without a broker or ESP32.
"""

import json

import pytest

from database import open_database
from mqtt_handler import Gateway, TOPICS

TOPIC = "pods/pod-01/heartbeat"


def message(**changes):
    # Based on the real heartbeat captured after the occupied transition.
    fields = dict(device_id="pod-01", boot_id="14485bd158e548d7", sequence=5,
                  occupancy="OCCUPIED", sensor_health="OK", uptime_ms=69714, quiet_ms=6312)
    return json.dumps({**fields, **changes}).encode()


@pytest.fixture
def gateway(tmp_path):
    db = open_database(tmp_path / "test.db")
    yield Gateway(db)
    db.close()


def count(gateway):
    return gateway.db.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0]


def test_timeout_and_recovery(gateway):
    assert gateway.occupancy == "UNKNOWN"
    gateway.receive(TOPIC, message())
    now = gateway.last_seen
    gateway.check_timeout(now + 29.99)
    assert gateway.occupancy == "OCCUPIED"
    gateway.check_timeout(now + 30)
    assert gateway.occupancy == "UNKNOWN"
    gateway.receive(TOPIC, message(sequence=8, occupancy="VACANT", uptime_ms=99714))
    assert gateway.occupancy == "VACANT"


@pytest.mark.parametrize("bad", [
    b"broker-test", b"[]", b"\xff", b"{}", b"x" * 385,
    message(device_id="pod-02"), message(sequence=True), message(sequence=0),
    message(boot_id=None), message(sensor_health="GOOD"), message(occupancy="empty"),
    message(uptime_ms=-1), message(quiet_ms=70000), message(sequence=2**32),
    message().replace(b"{", b'{"occupancy":"VACANT",'),
])
def test_bad_input(gateway, bad):
    gateway.receive(TOPIC, bad)
    assert gateway.last_seen is None
    assert count(gateway) == 0


def test_replay_does_not_refresh(gateway):
    gateway.receive(TOPIC, message())
    now = gateway.last_seen
    gateway.receive(TOPIC, message())
    gateway.receive(TOPIC, message(sequence=4))
    gateway.receive(TOPIC, message(sequence=6, uptime_ms=69000))
    gateway.receive(TOPIC, message(sequence=7), retained=True)
    gateway.receive("pods/pod-01/raw", message(sequence=8))
    assert gateway.last_seen == now
    assert count(gateway) == 1


def test_restart_and_old_boot(tmp_path):
    path = tmp_path / "restart.db"
    db = open_database(path)
    Gateway(db).receive(TOPIC, message())
    db.close()
    db = open_database(path)
    gateway = Gateway(db)
    gateway.receive(TOPIC, message())
    assert gateway.last_seen is None
    gateway.receive(TOPIC, message(sequence=1, boot_id="220bbc48ee45a918", occupancy="VACANT"))
    gateway.receive(TOPIC, message(sequence=6))
    assert count(gateway) == 2
    assert gateway.occupancy == "VACANT"
    db.close()


def test_delayed_sample(gateway, monkeypatch):
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100)
    gateway.receive(TOPIC, message())
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 145)
    gateway.receive(TOPIC, message(sequence=6, uptime_ms=79714))
    assert gateway.last_seen is None
    assert count(gateway) == 1


@pytest.mark.parametrize("health,state", [
    ("FAILED", "VACANT"), ("DEGRADED", "VACANT"), ("OK", "CHECKING"), ("OK", "WAITING")
])
def test_uncertain_readings_are_logged(gateway, health, state):
    gateway.receive(TOPICS[2], message(sensor_health=health, occupancy=state))
    assert gateway.occupancy == "UNKNOWN"
    assert gateway.db.execute("SELECT sensor_health, occupancy FROM telemetry").fetchone() == (health, state)


def test_vacancy_invalidated_by_fault_and_disconnect(gateway):
    gateway.receive(TOPIC, message(occupancy="VACANT"))
    assert gateway.occupancy == "VACANT"
    gateway.receive(TOPICS[2], message(sequence=6, occupancy="VACANT", sensor_health="FAILED"))
    assert gateway.occupancy == "UNKNOWN"
    gateway.receive(TOPIC, message(sequence=7, occupancy="VACANT"))
    assert gateway.occupancy == "VACANT"
    gateway.invalidate("connection lost")
    assert gateway.occupancy == "UNKNOWN"
    assert gateway.last_seen is None


def test_gateway_booking_cycle(gateway, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from booking import create, list_bookings

    start = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
    end = start + timedelta(minutes=5)
    create(gateway.db, "A", start, end, now=start - timedelta(minutes=1))
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100)
    gateway.receive(TOPIC, message())
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 130)
    gateway.tick(now=start)
    assert list_bookings(gateway.db)[0][-1] == "WAITING_FOR_ARRIVAL"
    gateway.receive(TOPIC, message(sequence=6, uptime_ms=99714))
    gateway.tick(now=start)
    gateway.receive(TOPIC, message(sequence=6, uptime_ms=99714))
    gateway.tick(now=start)
    gateway.invalidate("offline")
    gateway.tick(now=end)
    events = gateway.db.execute("SELECT event FROM booking_events ORDER BY id").fetchall()
    assert [row[0] for row in events] == [
        "CREATED", "WAITING_FOR_ARRIVAL", "CHECKED_IN", "COMPLETED"]


@pytest.mark.parametrize("scenario", [
    "vacant", "occupied", "failed", "uncertain", "gap", "reboot", "restart",
    "offline", "delay", "missing", "late_start", "fast_reconnect",
])
def test_no_show(gateway, monkeypatch, scenario):
    from datetime import datetime, timedelta, timezone
    from booking import create, list_bookings

    db = gateway.db
    start = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
    end = start + timedelta(minutes=5)
    create(db, "A", start, end, now=start - timedelta(minutes=1))
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100 + second)
    boot = "14485bd158e548d7"
    for index, second in enumerate([-5, 0, 5, 15, 25, 30, 35, 45]):
        now = start + timedelta(seconds=second)
        if second in (0, 30):
            gateway.tick(now=now)
            assert list_bookings(db)[0][-1] != "RELEASED"
            continue
        if second == -5 and scenario == "late_start":
            continue
        if second == 15:
            if scenario == "restart":
                gateway = Gateway(db)
            if scenario == "offline":
                gateway.invalidate("offline")
            if scenario == "reboot":
                boot = "220bbc48ee45a918"
            if scenario == "gap":
                continue
        state = "VACANT"
        health = "OK"
        if second == 15:
            if scenario == "occupied":
                state = "OCCUPIED"
            if scenario == "failed":
                health = "FAILED"
            if scenario == "uncertain":
                state = "POSSIBLY_VACANT"
        sequence = index + 1 - int(second > 0) - int(second > 30)
        sequence += int(scenario == "missing" and second >= 15)
        uptime = 700000 + second * 1000 - 4000 * int(scenario == "delay" and second == 15)
        payload = message(occupancy=state, sensor_health=health, sequence=sequence,
                          boot_id=boot, uptime_ms=uptime)
        # Firmware starts every MQTT session with a state announcement,
        # even when the boot ID, sequence and measured state are continuous.
        topic = TOPICS[0] if scenario == "fast_reconnect" and second == 15 else TOPIC
        gateway.receive(topic, payload, received_at=now)
        gateway.tick(now=now)

    expected = {"vacant": "RELEASED", "occupied": "CHECKED_IN"}.get(scenario, "PROTECTED")
    assert list_bookings(db)[0][-1] == expected
    if scenario == "vacant":
        assert db.execute("SELECT COUNT(*) FROM booking_events WHERE event='RELEASED'").fetchone() == (1,)
        create(db, "Replacement", start + timedelta(minutes=1), end, now=now)


@pytest.mark.parametrize("minutes,limit,interruption", [
    (30, 660, None), (60, 1200, None), (30, 660, "return"),
    (30, 660, "fault"), (30, 660, "gap"), (30, 660, "reconnect"),
    (30, 660, "quiet_reset"), (30, 660, "unconfirmed"),
])
def test_continuous_absence(gateway, monkeypatch, minutes, limit, interruption):
    from datetime import datetime, timedelta, timezone
    from booking import create, list_bookings

    start = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
    end = start + timedelta(minutes=minutes)
    create(gateway.db, "A", start, end, now=start)
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100 + second)
    # Interrupt just before release. Even a high device quiet counter cannot
    # bridge a fault, missing report or repeated MQTT state announcement.
    reset = 630 if interruption else 0
    if interruption == "quiet_reset":
        # Motion between two POSSIBLY_VACANT heartbeats.
        reset = 300
    release = reset + limit
    if interruption == "unconfirmed":
        release = limit + 10
    previous = None
    for second in range(0, release + 1, 10):
        now = start + timedelta(seconds=second)
        if interruption == "gap" and second == 620:
            continue
        quiet = second
        if interruption in ("return", "quiet_reset") and second >= reset:
            quiet -= reset
        state = "VACANT" if quiet >= 600 else "POSSIBLY_VACANT"
        if second == 0 or (interruption == "return" and second == reset):
            state = "OCCUPIED"
        if interruption == "unconfirmed" and second < release and second:
            state = "POSSIBLY_VACANT"
        health = "FAILED" if interruption == "fault" and second == 620 else "OK"
        announcement = state != previous or (interruption == "reconnect" and second == reset)
        previous = state
        gateway.receive(TOPICS[0] if announcement else TOPIC,
                        message(sequence=1 + second // 10, uptime_ms=100000 + second * 1000,
                                quiet_ms=quiet * 1000, occupancy=state, sensor_health=health),
                        received_at=now)
        gateway.tick(now=now)
        expected = "CHECKED_IN" if second < release else "RELEASED"
        assert list_bookings(gateway.db)[0][-1] == expected, second

    gateway.tick(now=now)
    assert gateway.db.execute("SELECT COUNT(*) FROM booking_events WHERE event='RELEASED'").fetchone() == (1,)
    create(gateway.db, "Replacement", now, end, now=now)
