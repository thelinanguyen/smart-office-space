"""Check the Flask dashboard using a test client and simulated readings.

Exercise reservation forms, status labels, upcoming bookings and Helsinki
daylight saving transitions without opening a browser.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app import LOCAL, create_app, local_start
from database import open_database


def test_calendar(tmp_path):
    path = tmp_path / "demo.db"
    client = create_app(path).test_client()
    assert b"Awaiting first report" in client.get("/").data
    day = (datetime.now(LOCAL).date() + timedelta(days=2)).isoformat()
    with client.session_transaction() as session:
        token = session["token"]
    form = dict(day=day, clock="11:00", minutes="30", title="A <script>")
    assert client.post("/bookings", data=form).status_code == 403
    form["token"] = token
    result = client.post("/bookings", data=form, follow_redirects=True)
    assert result.request.path == "/"
    assert b"Reservation #1 created" in result.data and b"A &lt;script&gt;" in result.data
    assert b"Overlaps reservation" in client.post("/bookings", data=form, follow_redirects=True).data
    assert b"Cancelled" in client.post("/bookings/1/cancel", data=form, follow_redirects=True).data
    assert b"Reservation #2 created" in client.post("/bookings", data=form, follow_redirects=True).data
    assert client.get("/?day=oops").status_code == 400


@pytest.mark.parametrize("age,health,expected", [(1,"OK","Vacant"), (31,"OK","Offline"),
                                                (1,"FAILED","Sensor fault")])
def test_sensor_display(tmp_path, age, health, expected):
    path = tmp_path / "sensor.db"
    db = open_database(path)
    when = datetime.now(timezone.utc) - timedelta(seconds=age)
    with db:
        db.execute("INSERT INTO telemetry VALUES(NULL, ?, 'heartbeat','pod-01','boot',1,'VACANT',?,600000,600000)",
                   (when.isoformat(), health))
    db.close()
    html = create_app(path).test_client().get("/live").text
    assert f"<strong>{expected}</strong>" in html
    assert "Unreserved" in html


def test_helsinki_offsets():
    assert local_start("2027-01-21", "10:00").hour == 8
    assert local_start("2027-07-21", "10:00").hour == 7
    for day in ("2027-03-28", "2027-10-31"):
        with pytest.raises(ValueError):
            local_start(day, "03:30")


def test_upcoming_reservation_display(tmp_path):
    client = create_app(tmp_path / "next.db").test_client()
    client.get("/")
    with client.session_transaction() as session:
        token = session["token"]
    day = (datetime.now(LOCAL).date() + timedelta(days=2)).isoformat()
    client.post("/bookings", data=dict(day=day, clock="10:30", minutes="15",
                                       title="Upcoming", token=token))
    html = client.get("/live?day=" + day).text
    assert "Next · Upcoming" in html and "data-start=" in html
    assert 'data-cancel="#1 · Upcoming · 10:30"' in html
    assert "<strong>Unreserved</strong>" in html


@pytest.mark.parametrize("state,health,expected", [
    ("WAITING", "DEGRADED", "Initializing"),
    ("CHECKING", "OK", "Checking"),
    ("CHECKING", "DEGRADED", "Checking"),
    ("OCCUPIED", "OK", "Occupied"),
    ("POSSIBLY_VACANT", "OK", "Occupied — verifying vacancy"),
    ("POSSIBLY_VACANT", "DEGRADED", "Unknown"),
    ("VACANT", "DEGRADED", "Unknown"),
    ("WAITING", "FAILED", "Sensor fault"),
])
def test_display_only(tmp_path, state, health, expected):
    from mqtt_handler import Gateway
    from test_gateway import TOPIC, message

    path = tmp_path / "labels.db"
    db = open_database(path)
    gateway = Gateway(db)
    gateway.receive(TOPIC, message(occupancy=state, sensor_health=health))
    assert gateway.occupancy == ("OCCUPIED" if state == "OCCUPIED" else "UNKNOWN")
    db.close()
    html = create_app(path).test_client().get("/live").text
    assert f"<strong>{expected}</strong>" in html
