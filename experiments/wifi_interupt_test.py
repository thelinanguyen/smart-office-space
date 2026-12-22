"""Check whether a booking survives a brief ESP32 Wi-Fi interruption.

This hardware test creates a one-minute reservation in gateway/pod.db
after confirmed vacancy. If the gateway is waiting for arrival and a
healthy vacancy heartbeat arrives, it requests a disconnect over USB.
Keep Minicom closed and inspect the printed reports and booking events
to verify that the interruption occurred and the booking was protected.
"""

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import sys
import time

import serial

GATEWAY = Path(__file__).resolve().parents[1] / "gateway"
sys.path.insert(0, str(GATEWAY))
from booking import create


def now():
    return datetime.now(timezone.utc)


def log(*args):
    print(now().astimezone().isoformat(timespec="milliseconds"), *args, flush=True)


def latest(db):
    return db.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()


def vacant(row, max_age=13):
    age = (now() - datetime.fromisoformat(row["received_utc"])).total_seconds()
    return (0 <= age < max_age and row["sensor_health"] == "OK"
            and row["occupancy"] == "VACANT" and row["quiet_ms"] >= 600000)


def command(port, text):
    port.write((text + "\r").encode())
    time.sleep(0.65)
    response = port.read_all().decode(errors="replace")
    return re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", response)


def check_free(db):
    if db.execute("""SELECT 1 FROM booking_states WHERE state NOT IN
                     ('COMPLETED','CANCELLED','RELEASED') LIMIT 1""").fetchone():
        raise SystemExit("Another reservation exists. No interruption attempted.")


def trial(db, port):
    check_free(db)
    time.sleep(2)
    command(port, "")
    for _ in range(10):
        reply = command(port, "telemetry")
        if "MQTT online, mode event" in reply:
            break
        log("Waiting for online Zephyr shell", re.findall(r"MQTT [a-z]+, mode [a-z]+", reply))
        time.sleep(2)
    else:
        raise SystemExit("Could not verify device. Do not leave desk.")
    log("READY: MQTT online, event mode. Waiting for healthy VACANT heartbeat.")
    deadline = time.monotonic() + 16 * 60
    last_id = None
    while time.monotonic() < deadline:
        reading = latest(db)
        if reading["id"] != last_id:
            last_id = reading["id"]
            log(reading["sequence"], reading["occupancy"], reading["sensor_health"],
                "quiet ms", reading["quiet_ms"])
        if vacant(reading, 2) and reading["topic"].endswith("/heartbeat"):
            break
        time.sleep(0.4)
    else:
        raise SystemExit("No qualifying vacancy. No booking created.")

    check_free(db)
    if "MQTT online, mode event" not in command(port, "telemetry"):
        raise SystemExit("Telemetry unavailable before booking.")
    boot = reading["boot_id"]
    start = now() + timedelta(seconds=3)
    end = start + timedelta(minutes=1)
    number = create(db, "T08 Wi-Fi interruption", start, end)
    log("Reservation", number, "start", start.astimezone(), "end", end.astimezone())

    def state():
        return db.execute("SELECT state FROM booking_states WHERE id=?", (number,)).fetchone()[0]

    time.sleep(5)
    log("State", state())
    # Interrupt just after the first in-booking heartbeat. Leave the host radio alone.
    while now() < start + timedelta(seconds=13):
        r = latest(db)
        if not vacant(r) or r["boot_id"] != boot or state() != "WAITING_FOR_ARRIVAL":
            log("Preconditions changed. Skipping interruption.")
            break
        if r["sequence"] == reading["sequence"] + 1 and r["topic"].endswith("/heartbeat"):
            log("Sending wifi disconnect after", r["sequence"], "boot", boot)
            sent = time.monotonic()
            reply = command(port, "wifi disconnect")
            log("Console response", re.findall(r"Disconnect[^\r\n]*", reply))
            for _ in range(40):
                time.sleep(0.5)
                out = port.read_all().decode(errors="replace")
                for line in re.findall(r"Wi-Fi join request returned .|MQTT connected|MQTT unavailable", out):
                    log(line)
                new = latest(db)
                if new["id"] != r["id"]:
                    log("First new report after", round(time.monotonic()-sent, 3), "s",
                        new["sequence"], new["topic"], new["occupancy"], new["boot_id"])
                    break
            break
        time.sleep(0.2)
    else:
        log("Missed interruption window. Inconclusive.")
    for seconds in (32, 46, 63):
        time.sleep(max(0, (start + timedelta(seconds=seconds) - now()).total_seconds()))
        log("Booking", number, state())
    for event in db.execute("SELECT event,occurred_utc FROM booking_events WHERE reservation_id=? ORDER BY id", (number,)):
        log(*event)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="/dev/ttyUSB0")
    args = parser.parse_args()
    db = sqlite3.connect((GATEWAY / "pod.db").as_uri()+"?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    try:
        check_free(db)
        with serial.Serial(args.port, 115200, timeout=0.25, exclusive=True) as board:
            trial(db, board)
    finally:
        db.close()
