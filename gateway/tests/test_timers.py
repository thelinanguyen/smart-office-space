"""Verify timer editing, isolation and actual board feedback without hardware."""
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

import timers
from app import create_app
from booking import create, list_bookings
from database import open_database
from mqtt_handler import DEMO_TOPICS, Gateway
from test_gateway import message


@pytest.fixture
def demo(tmp_path):
    path = tmp_path / "demo.db"
    client = create_app(path, quick_demo=True).test_client()
    db = open_database(path)
    gateway = Gateway(db, quick_demo=True)
    page = client.get("/developer")
    assert "Quick demo" in page.text and "Waiting for ESP32" in page.text
    with client.session_transaction() as session:
        form = dict(token=session["token"], vacancy="600", grace="30",
                    absence="660", green="300", on_vacancy="0")
    yield client, gateway, form
    db.close()


def test_regular_dashboard_has_no_controls(tmp_path):
    path = tmp_path / "normal.db"
    client = create_app(path).test_client()
    assert "Developer" not in client.get("/").text
    assert client.get("/developer").status_code == 404
    assert client.get("/developer/status").status_code == 404
    assert client.post("/developer").status_code == 404
    db = open_database(path)
    broker = Mock()
    Gateway(db).sync_timers(broker)
    broker.publish.assert_not_called()
    assert not db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'demo_%'").fetchall()
    db.close()


@pytest.mark.parametrize("key, bad", [
    ("token", ""), ("vacancy", "4"), ("vacancy", "3601"), ("grace", "0"),
    ("grace", "3.5"), ("absence", "-1"), ("absence", "86401"),
    ("green", "0"), ("green", "3601"), ("on_vacancy", "yes"),
])
def test_reject_invalid_settings(demo, key, bad):
    client, gateway, form = demo
    form[key] = bad
    response = client.post("/developer", data=form, follow_redirects=True)
    if key == "token":
        assert response.status_code == 403
    else:
        assert "notice error" in response.text
    assert timers.load(gateway.db) == timers.QUICK


def test_switch_preset_retry_and_board_restart(demo, monkeypatch):
    client, gateway, form = demo
    broker = Mock()
    clock = 100
    monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: clock)
    gateway.receive(DEMO_TOPICS[0], message(occupancy="VACANT", timers=[20, 60, 1]))
    assert gateway.vacancy
    assert "ESP32 confirmed" in client.get("/developer/status").text
    assert client.post("/developer", data=form).status_code == 303
    assert timers.load(gateway.db) == timers.NORMAL
    assert "Waiting for confirmation" in client.get("/developer/status").text
    gateway.tick()
    assert gateway.occupancy == "UNKNOWN" and gateway.vacancy is None
    gateway.sync_timers(broker)
    gateway.sync_timers(broker)
    broker.publish.assert_called_once_with(timers.CONTROL_TOPIC, b"\x02\x58\x01\x2c\x00",
                                           qos=0, retain=False)
    clock += 5
    gateway.sync_timers(broker)
    assert broker.publish.call_count == 2
    report = message(sequence=6, uptime_ms=74714, timers=[600, 300, 0])
    gateway.receive(DEMO_TOPICS[0], report, retained=True)
    assert "ESP32 confirmed" not in client.get("/developer/status").text
    gateway.receive(DEMO_TOPICS[0], report)
    assert "ESP32 confirmed" in client.get("/developer/status").text
    assert "600 s vacancy" in client.get("/live").text
    clock += 5
    gateway.sync_timers(broker)
    assert broker.publish.call_count == 2
    gateway.receive(DEMO_TOPICS[0], message(boot_id="1234567890abcdef", timers=[20, 60, 1]))
    assert gateway.occupancy == "UNKNOWN"
    gateway.sync_timers(broker)
    assert broker.publish.call_count == 3
    assert Gateway(gateway.db, quick_demo=True).settings == timers.NORMAL


def test_stale_legacy_and_invalid_reports(demo):
    client, gateway, form = demo
    stale = datetime.now(timezone.utc) - timedelta(seconds=31)
    timers.feedback(gateway.db, stale, timers.QUICK.board)
    assert "Waiting for ESP32" in client.get("/developer/status").text
    gateway.receive(DEMO_TOPICS[1], message())
    assert "Firmware update needed" in client.get("/developer/status").text
    for bad in ([20, 60], [20, 60, True], [1, 60, 0], [20, 0, 0], [20, 60, 2], None):
        gateway.receive(DEMO_TOPICS[0], message(sequence=6, timers=bad))
    assert "ESP32 confirmed" not in client.get("/developer/status").text
    assert gateway.sequence == 5
    client.post("/developer", data=form)
    gateway.receive(DEMO_TOPICS[1], message(sequence=6, uptime_ms=70000))
    assert gateway.occupancy == "UNKNOWN"


@pytest.mark.parametrize("arrive,release", [(False, 10), (True, 80)])
def test_custom_booking_timers_applied_without_restart(demo, monkeypatch, arrive, release):
    client, gateway, form = demo
    form.update(vacancy="15", grace="10", absence="80", green="40", on_vacancy="1")
    client.post("/developer", data=form)
    assert "Custom" in client.get("/live").text
    start = datetime.now(timezone.utc)
    create(gateway.db, "Test", start, start + timedelta(minutes=3), now=start)
    for seq, second in enumerate(range(-10, release + 1, 10), 1):
        now = start + timedelta(seconds=second)
        monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100 + second)
        state = "VACANT"
        if arrive and second == 0:
            state = "OCCUPIED"
        if arrive and second == 10:
            state = "POSSIBLY_VACANT"
        quiet = second if arrive and second >= 0 else second + 100
        gateway.receive(DEMO_TOPICS[1], message(
            sequence=seq, occupancy=state, uptime_ms=200000 + second * 1000,
            quiet_ms=quiet * 1000, timers=[15, 40, 1]), received_at=now)
        gateway.tick(now=now)
        assert (list_bookings(gateway.db)[0][-1] == "RELEASED") == (second == release)
    assert Gateway(gateway.db, quick_demo=True).settings == timers.Timers(15, 10, 80, 40, True)
