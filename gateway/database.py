"""Store sensor reports and reservation history in SQLite.

Create the tables and the booking_states view used by the gateway and
dashboard. Check boot IDs, sequence numbers and uptime against saved
reports so duplicate or outdated messages cannot refresh occupancy.
"""

from pathlib import Path
import sqlite3


DEFAULT_DB = Path(__file__).with_name("pod.db")
QUICK_DEMO_DB = Path(__file__).with_name("quick-demo.db")


def parse_calendar_args(parser):
    """Keep the launcher, subscriber and dashboard on the same calendar."""
    calendar = parser.add_mutually_exclusive_group()
    calendar.add_argument("--db", type=Path, default=DEFAULT_DB)
    calendar.add_argument("--quick-demo", "--developer", action="store_true",
                          help="Use the isolated filming calendar and adjustable timers")
    args = parser.parse_args()
    if args.quick_demo:
        args.db = QUICK_DEMO_DB
    elif args.db.resolve() == QUICK_DEMO_DB.resolve():
        parser.error("Use --quick-demo for the filming calendar.")
    return args


def open_database(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("""
        CREATE TABLE IF NOT EXISTS telemetry (
            id INTEGER PRIMARY KEY,
            received_utc TEXT NOT NULL,
            topic TEXT NOT NULL,
            device_id TEXT NOT NULL,
            boot_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            occupancy TEXT NOT NULL,
            sensor_health TEXT NOT NULL,
            uptime_ms INTEGER NOT NULL,
            quiet_ms INTEGER NOT NULL,
            UNIQUE(device_id, boot_id, sequence)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS reservations (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 80),
            start_utc TEXT NOT NULL,
            end_utc TEXT NOT NULL CHECK(end_utc > start_utc),
            status TEXT NOT NULL CHECK(status IN ('SCHEDULED', 'CANCELLED'))
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS booking_events (
            id INTEGER PRIMARY KEY,
            reservation_id INTEGER NOT NULL REFERENCES reservations(id),
            occurred_utc TEXT NOT NULL,
            event TEXT NOT NULL
        )
    """)
    # Keep the Phase 6.2 calendar unchanged. The latest transition survives
    # restarts and the view gives the CLI and the decision loop the same state.
    db.execute("""
        CREATE INDEX IF NOT EXISTS events_by_reservation
        ON booking_events(reservation_id, id DESC)
    """)
    db.execute("""
        CREATE VIEW IF NOT EXISTS booking_states AS
        SELECT r.id, r.title, r.start_utc, r.end_utc,
               COALESCE((SELECT NULLIF(event, 'CREATED') FROM booking_events
                         WHERE reservation_id = r.id ORDER BY id DESC LIMIT 1),
                        r.status) AS state
        FROM reservations AS r
    """)
    return db


def record(db, topic, sample, received_utc):
    """Reject replay even after a gateway restart. Sequence gaps are legal."""
    with db:
        previous = db.execute(
            "SELECT boot_id, sequence, uptime_ms FROM telemetry ORDER BY id DESC LIMIT 1"
        ).fetchone()
        boot = sample["boot_id"]
        if previous and boot == previous[0]:
            if sample["sequence"] <= previous[1] or sample["uptime_ms"] < previous[2]:
                return False
        elif db.execute(
            "SELECT 1 FROM telemetry WHERE device_id = ? AND boot_id = ? LIMIT 1",
            (sample["device_id"], boot),
        ).fetchone():
            # A newer boot has already been seen. Never switch back to an old one.
            return False

        db.execute("""
            INSERT INTO telemetry
                (received_utc, topic, device_id, boot_id, sequence, occupancy,
                 sensor_health, uptime_ms, quiet_ms)
            VALUES (:received_utc, :topic, :device_id, :boot_id, :sequence,
                    :occupancy, :sensor_health, :uptime_ms, :quiet_ms)
        """, {**sample, "topic": topic, "received_utc": received_utc})
    return True
