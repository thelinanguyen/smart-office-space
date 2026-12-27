"""Exercise the isolated filming calendar without hardware or a real clock."""
import argparse
from datetime import datetime, timedelta, timezone
import sys

import pytest

from app import create_app
from booking import create, list_bookings
from database import DEFAULT_DB, QUICK_DEMO_DB, open_database, parse_calendar_args
from mqtt_handler import DEMO_TOPICS, TOPICS, Gateway
from test_gateway import message


def test_separate_calendar(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["start.py", "--quick-demo"])
    assert parse_calendar_args(argparse.ArgumentParser()).db == QUICK_DEMO_DB != DEFAULT_DB
    monkeypatch.setattr(sys, "argv", ["start.py", "--quick-demo", "--db", str(DEFAULT_DB)])
    with pytest.raises(SystemExit):
        parse_calendar_args(argparse.ArgumentParser())
    client = create_app(tmp_path / "demo.db", quick_demo=True).test_client()
    page = client.get("/").text
    assert "Quick demo" in page and 'value="3" required' in page
    assert "Quick demo" not in create_app(tmp_path / "regular.db").test_client().get("/").text


@pytest.mark.parametrize("demo", [True, False])
def test_topic_isolation(demo):
    db = open_database(":memory:")
    gateway = Gateway(db, quick_demo=demo)
    own, other = (DEMO_TOPICS, TOPICS) if demo else (TOPICS, DEMO_TOPICS)
    gateway.receive(other[0], message(occupancy="VACANT"))
    assert gateway.last_seen is None and gateway.occupancy == "UNKNOWN"
    gateway.receive(own[0], message(occupancy="OCCUPIED"))
    assert gateway.occupancy == "OCCUPIED"
    assert db.execute("SELECT topic FROM telemetry").fetchall() == [(own[0],)]
    db.close()


@pytest.mark.parametrize("scenario,minutes,decision,expected", [
    ("normal", 1, 60, "COMPLETED"),
    ("no_show", 2, 30, "RELEASED"),
    ("late_vacancy", 2, 30, "PROTECTED"),
    ("reconnect", 2, 30, "PROTECTED"),
    ("leave", 3, 80, "RELEASED"),
    ("leave", 6, 140, "RELEASED"),
    ("return", 3, 80, "CHECKED_IN"),
])
def test_quick_booking(monkeypatch, scenario, minutes, decision, expected):
    db = open_database(":memory:")
    gateway = Gateway(db, quick_demo=True)
    start = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
    create(db, "Test", start, start + timedelta(minutes=minutes), now=start)
    previous = None
    for seq, second in enumerate(range(-10, decision + 1, 10), 1):
        now = start + timedelta(seconds=second)
        monkeypatch.setattr("mqtt_handler.time.monotonic", lambda: 100 + second)
        state, quiet = "VACANT", second + 40
        if scenario == "late_vacancy" and second <= 0:
            state, quiet = "CHECKING", 0
        if scenario in ("normal", "leave", "return") and second >= 10:
            state, quiet = "OCCUPIED", 0
            if scenario != "normal" and second >= 30:
                quiet = second - 20
                state = "POSSIBLY_VACANT" if quiet < 20 else "VACANT"
            if scenario == "return" and second >= 70:
                state, quiet = "OCCUPIED", 0
        announce = previous != state or (scenario == "reconnect" and second == 10)
        gateway.receive(DEMO_TOPICS[0 if announce else 1],
                        message(sequence=seq, occupancy=state, uptime_ms=100000 + second * 1000,
                                quiet_ms=quiet * 1000), received_at=now)
        gateway.tick(now=now)
        previous = state
        if second < decision:
            assert list_bookings(db)[0][-1] != "RELEASED"
    assert list_bookings(db)[0][-1] == expected
    db.close()
