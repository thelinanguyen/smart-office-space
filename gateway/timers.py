"""Timer settings for the isolated demo calendar and its ESP32."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re
import struct

CONTROL_TOPIC = "control/pod-01/demo/timers"

# Seconds. These bounds also drive the number inputs in the dashboard.
FIELDS = {
    "vacancy": ("Vacancy confirmation", 5, 3600),
    "grace": ("No-show grace period", 1, 3600),
    "absence": ("Minimum absence", 1, 86400),
    "green": ("Manual green timeout", 1, 3600),
}


@dataclass(frozen=True)
class Timers:
    vacancy: int
    grace: int
    absence: int
    green: int
    on_vacancy: bool

    @property
    def board(self):
        return self.vacancy, self.green, int(self.on_vacancy)

    @property
    def label(self):
        return "Normal" if self == NORMAL else "Quick demo" if self == QUICK else "Custom"

    def command(self):
        # See firmware/src/demo_timers.h. The gateway owns grace and absence.
        return struct.pack("!HHB", *self.board)


NORMAL = Timers(600, 30, 660, 300, False)
QUICK = Timers(20, 30, 60, 60, True)


def parse_form(form):
    values = {}
    for key, (label, low, high) in FIELDS.items():
        raw = form.get(key, "")
        if not re.fullmatch(r"[0-9]{1,5}", raw) or not low <= int(raw) <= high:
            raise ValueError(f"{label} must be a whole number from {low} to {high} seconds.")
        values[key] = int(raw)
    if form.get("on_vacancy") not in ("0", "1"):
        raise ValueError("Select how manual green ends.")
    return Timers(**values, on_vacancy=form["on_vacancy"] == "1")


def reported(sample):
    """Old demo builds have no readback. Never mistake them for an acknowledgement."""
    if "timers" not in sample:
        return None
    t = sample["timers"]
    if (not isinstance(t, list) or len(t) != 3 or any(type(x) is not int for x in t)
            or not 5 <= t[0] <= 3600 or not 1 <= t[1] <= 3600 or t[2] not in (0, 1)):
        raise ValueError("invalid device timers")
    return tuple(t)


def initialize(db):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS demo_timers (
            id INTEGER PRIMARY KEY CHECK(id=1), vacancy INTEGER, grace INTEGER,
            absence INTEGER, green INTEGER, on_vacancy INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS demo_feedback (
            id INTEGER PRIMARY KEY CHECK(id=1), received_utc TEXT,
            vacancy INTEGER, green INTEGER, on_vacancy INTEGER)""")


def load(db):
    row = db.execute("SELECT vacancy, grace, absence, green, on_vacancy FROM demo_timers").fetchone()
    return Timers(*row[:4], bool(row[4])) if row else QUICK


def save(db, config):
    with db:
        db.execute("INSERT OR REPLACE INTO demo_timers VALUES(1, ?, ?, ?, ?, ?)",
                   (config.vacancy, config.grace, config.absence, config.green, config.on_vacancy))


def feedback(db, received_at, board):
    with db:
        db.execute("INSERT OR REPLACE INTO demo_feedback VALUES(1, ?, ?, ?, ?)",
                   (received_at.isoformat(), *(board or (None, None, None))))


def status(db, config, stale_seconds):
    row = db.execute("SELECT received_utc, vacancy, green, on_vacancy FROM demo_feedback").fetchone()
    if not row or not 0 <= (datetime.now(timezone.utc) - datetime.fromisoformat(row[0])).total_seconds() < stale_seconds:
        return "offline", "Waiting for ESP32", "Check the demo firmware, Wi-Fi and broker."
    if row[1] is None:
        return "pending", "Firmware update needed", "Flash the updated demo firmware to enable timer control."
    if row[1:] != config.board:
        return "pending", "Waiting for confirmation", "If this persists, restart the demo broker to refresh its permissions."
    return "ready", "ESP32 confirmed", "Vacancy and manual green match the latest device report."
