from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from booking import cancel, create, list_bookings
from database import open_database

NOW = datetime(2026, 12, 17, 8, tzinfo=timezone.utc)


def at(minutes):
    return NOW + timedelta(minutes=minutes)


@pytest.fixture
def db(tmp_path):
    connection = open_database(tmp_path / "calendar.db")
    yield connection
    connection.close()


@pytest.mark.parametrize("start,end", [(15, 45), (30, 60), (45, 50), (45, 75), (20, 70)])
def test_overlaps(db, start, end):
    create(db, "A", at(30), at(60), now=NOW)
    with pytest.raises(ValueError, match="Overlaps"):
        create(db, "B", at(start), at(end), now=NOW)
    assert len(list_bookings(db)) == 1
    assert db.execute("SELECT COUNT(*) FROM booking_events").fetchone() == (1,)


def test_adjacent_slots_and_timezones(db):
    create(db, "B", at(30), at(60), now=NOW)
    create(db, "A", at(10), at(30), now=NOW)
    create(db, "C", at(60), at(80), now=NOW)
    assert [row[1] for row in list_bookings(db)] == ["A", "B", "C"]
    with pytest.raises(ValueError, match="Overlaps"):
        create(db, "D", datetime.fromisoformat("2026-12-17T10:35+02:00"), at(50), now=NOW)


@pytest.mark.parametrize("title,start,end", [
    ("  ", at(10), at(20)), ("A", at(-10), at(10)), ("A", at(20), at(10)),
    ("A", at(10), at(10)), ("A", at(10).replace(tzinfo=None), at(20)),
])
def test_invalid_input(db, title, start, end):
    with pytest.raises(ValueError):
        create(db, title, start, end, now=NOW)
    assert list_bookings(db) == []


def test_cancellation_and_restart(tmp_path):
    path = tmp_path / "calendar.db"
    db = open_database(path)
    first = create(db, "Meeting A", at(30), at(60), now=NOW)
    cancel(db, first, now=NOW)
    with pytest.raises(ValueError):
        cancel(db, first, now=NOW)
    second = create(db, "Meeting B", at(30), at(60), now=NOW)
    with pytest.raises(ValueError):
        cancel(db, second, now=at(30))
    db.close()
    db = open_database(path)
    assert [r[-1] for r in list_bookings(db)] == ["CANCELLED", "SCHEDULED"]
    assert db.execute("SELECT reservation_id, event FROM booking_events ORDER BY id").fetchall() == [
        (first, "CREATED"), (first, "CANCELLED"), (second, "CREATED")]
    db.close()


def test_event_failure_rolls_back_reservation(db):
    db.execute("DROP TABLE booking_events")
    with pytest.raises(sqlite3.OperationalError):
        create(db, "A", at(30), at(60), now=NOW)
    assert not list_bookings(db)
