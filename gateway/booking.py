"""Manage reservations for Pod 01 and provide a command-line calendar.

The dashboard and CLI share the same overlap and cancellation checks.
The gateway calls advance() to apply timed transitions using occupancy
and vacancy evidence. Each transition adds an event to the booking history.
"""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from database import open_database


def utc_text(value):
    if value.utcoffset() is None:
        raise ValueError("Include the UTC offset, for example 2026-12-18T10:00+02:00")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def log_event(db, reservation_id, now, event):
    db.execute("""
        INSERT INTO booking_events (reservation_id, occurred_utc, event)
        VALUES (?, ?, ?)
    """, (reservation_id, now, event))


def create(db, title, start, end, *, now=None):
    title = title.strip()
    if not 1 <= len(title) <= 80 or not title.isprintable():
        raise ValueError("Use a short meeting label (1–80 printable characters)")
    start, end = utc_text(start), utc_text(end)
    if start >= end:
        raise ValueError("End must be after start")

    with db:
        # Reserve the write lock before checking availability. A second writer
        # must see the first writer's result before it can book the same slot.
        db.execute("BEGIN IMMEDIATE")
        current = utc_text(now or datetime.now(timezone.utc))
        if start < current:
            raise ValueError("Start time is in the past")
        conflict = db.execute("""
            SELECT id FROM booking_states
            WHERE state NOT IN ('CANCELLED', 'COMPLETED', 'RELEASED') AND start_utc < ? AND end_utc > ?
            LIMIT 1
        """, (end, start)).fetchone()
        if conflict:
            raise ValueError(f"Overlaps reservation #{conflict[0]}")
        row = db.execute("""
            INSERT INTO reservations (title, start_utc, end_utc, status)
            VALUES (?, ?, ?, 'SCHEDULED')
        """, (title, start, end))
        log_event(db, row.lastrowid, current, "CREATED")
        return row.lastrowid


def cancel(db, reservation_id, *, now=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = utc_text(now or datetime.now(timezone.utc))
        changed = db.execute("""
            UPDATE reservations SET status = 'CANCELLED'
            WHERE id = ? AND status = 'SCHEDULED' AND start_utc > ?
        """, (reservation_id, current))
        if not changed.rowcount:
            raise ValueError("Only an existing, future scheduled reservation can be cancelled")
        log_event(db, reservation_id, current, "CANCELLED")


def list_bookings(db):
    return db.execute("""
        SELECT id, title, start_utc, end_utc, state
        FROM booking_states ORDER BY start_utc, id
    """).fetchall()


MAX_GAP = timedelta(seconds=15)  # 10 s heartbeat plus scheduling margin
MIN_ABSENCE = timedelta(minutes=11)


def next_state(state, start, end, now, occupancy, grace_seconds, vacancy=None, absence=None,
               *, min_absence=MIN_ABSENCE):
    """Vacancy is the interval covered by consecutive trustworthy readings."""
    if state in ("CANCELLED", "COMPLETED", "RELEASED") or now < start:
        return state
    if now >= end:
        return "COMPLETED"
    if state == "CHECKED_IN":
        if occupancy == "VACANT" and absence:
            first, last = absence
            limit = max(min_absence, (end - start) / 3)
            if last <= now < last + MAX_GAP and last - max(first, start) >= limit:
                return "RELEASED"
        return state
    if occupancy == "OCCUPIED":
        return "CHECKED_IN"
    if state == "PROTECTED":
        return state
    deadline = start + timedelta(seconds=grace_seconds)
    if now >= deadline:
        if state == "WAITING_FOR_ARRIVAL" and occupancy == "VACANT" and vacancy:
            first, last = vacancy
            if first <= start and last <= now < last + MAX_GAP:
                if last >= deadline:
                    return "RELEASED"
                # Never release on a timer alone. Await the next heartbeat.
                return state
        return "PROTECTED"
    return "WAITING_FOR_ARRIVAL"


def advance(db, occupancy, grace_seconds=30, *, now=None, vacancy=None, absence=None,
            min_absence=MIN_ABSENCE):
    """Record each transition once, even across repeated heartbeat messages."""
    if grace_seconds <= 0:
        raise ValueError("Grace period must be positive")
    now = now or datetime.now(timezone.utc)
    timestamp = utc_text(now)
    now = now.astimezone(timezone.utc)
    changes = []
    with db:
        db.execute("BEGIN IMMEDIATE")
        due = db.execute("""
            SELECT id, start_utc, end_utc, state FROM booking_states
            WHERE start_utc <= ? AND state NOT IN ('CANCELLED', 'COMPLETED', 'RELEASED')
            ORDER BY start_utc
        """, (timestamp,)).fetchall()
        for number, start, end, state in due:
            target = next_state(state, datetime.fromisoformat(start), datetime.fromisoformat(end),
                                now, occupancy, grace_seconds, vacancy, absence,
                                min_absence=min_absence)
            if target != state:
                log_event(db, number, timestamp, target)
                changes.append((number, state, target))
    return changes


def local_time(value):
    return datetime.fromisoformat(value).astimezone().isoformat(" ", timespec="seconds")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path(__file__).with_name("pod.db"))
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("create")
    add.add_argument("title")
    timing = add.add_mutually_exclusive_group(required=True)
    timing.add_argument("--in-minutes", type=int)
    timing.add_argument("--start", help="ISO date and time with offset, e.g. 2026-12-18T10:00+02:00")
    add.add_argument("--duration", required=True, type=int, help="Meeting length in minutes")
    commands.add_parser("list")
    commands.add_parser("cancel").add_argument("id", type=int)
    args = parser.parse_args()
    db = open_database(args.db)
    try:
        if args.action == "create":
            if args.start is not None:
                start = datetime.fromisoformat(args.start)
            else:
                start = datetime.now(timezone.utc) + timedelta(minutes=args.in_minutes)
            end = start + timedelta(minutes=args.duration)
            booking_id = create(db, args.title, start, end)
            print(f"Created reservation #{booking_id} for Pod 01")
        elif args.action == "cancel":
            cancel(db, args.id)
            print(f"Cancelled reservation #{args.id}")
        else:
            rows = list_bookings(db)
            print("Pod 01 | local time" if rows else "No reservations for Pod 01")
            for number, title, start, end, status in rows:
                print(f"#{number} | {local_time(start)} to {local_time(end)} | {status} | {title}")
    except (ValueError, OverflowError) as error:
        parser.error(str(error))
    finally:
        db.close()


if __name__ == "__main__":
    main()
