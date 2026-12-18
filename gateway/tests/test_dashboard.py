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


@pytest.mark.parametrize("age,health,expected", [(1,"OK","Vacant"), (31,"OK","Unknown"),
                                                (1,"FAILED","Unknown")])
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
