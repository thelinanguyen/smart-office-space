"""Record one minute of ESP32 sensor readings and MQTT traffic.

Run with the gateway online and Minicom closed. The script starts the
firmware's comparison mode over USB, captures raw reports over MQTT and
replays them through the C detector. Each run gets a folder under runs/
with the raw messages, sample CSV and any captured traffic counters.
"""

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "firmware/src"
CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "smart-pod-demo"
COLUMNS = ("boot_id", "sequence", "uptime_ms", "pir", "pir_rise", "distance_mm",
           "ultrasonic_error", "occupancy", "sensor_health", "quiet_ms")
METHODS = ("pir_only", "ultrasonic_only", "combined")
SCENARIOS = {"still": "OCCUPIED", "typing": "OCCUPIED", "empty": "VACANT",
             "unlabelled": "UNLABELLED"}


def compile_detector(binary):
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-I", SRC, HERE / "occupancy_replay.c", SRC / "occupancy.c", "-o", binary], check=True)


def samples(lines):
    rows = []
    for line in lines:
        msg = json.loads(line)
        if msg.get("device_id") != "pod-01" or not all(k in msg for k in COLUMNS):
            raise ValueError("Unexpected raw message format")
        row = {key: msg[key] for key in COLUMNS}
        if any(type(row[k]) is not int for k in COLUMNS if k not in
               ("boot_id", "occupancy", "sensor_health")):
            raise ValueError("Non-integer sensor value")
        if rows:
            previous = rows[-1]
            if row["boot_id"] != previous["boot_id"]:
                raise ValueError("Device restarted during trial")
            if row["sequence"] == previous["sequence"] and row != previous:
                raise ValueError("Conflicting sequence numbers")
            if row["sequence"] < previous["sequence"] or row["uptime_ms"] < previous["uptime_ms"]:
                raise ValueError("Out-of-order telemetry")
            # Publishing and sampling run on different clocks. Never count
            # two copies of a sensor snapshot as two observations.
            if row["uptime_ms"] == previous["uptime_ms"]:
                continue
        rows.append(row)
    if not rows:
        raise ValueError("No raw readings received. Check the broker, Wi-Fi and serial port.")
    return rows


def replay(rows, binary):
    data = "".join(f"{r['uptime_ms']} {r['pir']} {r['pir_rise']} {r['distance_mm']}\n"
                   for r in rows)
    result = subprocess.run([binary], input=data, text=True, capture_output=True, check=True)
    for row, output in zip(rows, result.stdout.splitlines(), strict=True):
        row.update(zip((*METHODS, "short_mm", "medium_mm"), output.split(","), strict=True))
        state = row["occupancy"]
        row["live"] = state if row["sensor_health"] == "OK" and state in ("OCCUPIED", "VACANT") else "UNKNOWN"


def summarize(rows, label):
    start = rows[0]["uptime_ms"]
    span = rows[-1]["uptime_ms"] - start
    gap = max((b["uptime_ms"] - a["uptime_ms"] for a, b in zip(rows, rows[1:])), default=0)
    # A basic capture quality screen, not proof of complete sampling.
    usable = 58000 <= span <= 61000 and gap <= 1000 and len(rows) >= 240
    print(f"{len(rows)} distinct samples over {span / 1000:.1f} s. Largest gap {gap} ms.")
    print("PIR high or rising:", sum(r["pir"] == 1 or r["pir_rise"] == 1 for r in rows),
          "  Echo errors:", sum(r["ultrasonic_error"] != 0 for r in rows))
    if not usable:
        print("Incomplete capture. Exclude from comparisons and repeat.")
    if label == "UNLABELLED":
        print("No confirmed ground truth. Exclude from accuracy results.")
    print("Method             Occupied    Vacant   Unknown   First occupied")
    for method in (*METHODS, "live"):
        counts = [sum(r[method] == state for r in rows)
                  for state in ("OCCUPIED", "VACANT", "UNKNOWN")]
        first = next((f"{(r['uptime_ms'] - start)/1000:.1f}s"
                      for r in rows if r[method] == "OCCUPIED"), "none")
        print(f"{method:18} {counts[0]:8} {counts[1]:9} {counts[2]:9} {first:>16}")
    return usable


def preflight():
    db = HERE.parent / "gateway/pod.db"
    if not db.exists():
        raise ValueError("Start the gateway first.")
    conn = sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)
    try:
        if conn.execute("""SELECT 1 FROM booking_states
                WHERE state NOT IN ('CANCELLED','RELEASED','COMPLETED')
                AND unixepoch(start_utc) <= unixepoch()+120""").fetchone():
            raise ValueError("A reservation is active or imminent. Try after it ends.")
        last = conn.execute("""SELECT unixepoch()-unixepoch(received_utc), sensor_health
                               FROM telemetry ORDER BY id DESC LIMIT 1""").fetchone()
        if not last or not 0 <= last[0] < 30 or last[1] != "OK":
            raise ValueError("Wait for a fresh healthy heartbeat after sensor warm-up.")
    finally:
        conn.close()


def capture(port, path, settle):
    import serial
    match = re.search(r"^listener 1884 (\S+)$", (CONFIG / "broker.conf").read_text(), re.M)
    if not match:
        raise ValueError("Check the demo broker configuration")
    with serial.Serial(port, 115200, timeout=0.25, exclusive=True) as board:
        # Some USB bridges reset on open. Wait through warm-up if necessary.
        deadline = time.monotonic() + 95
        while True:
            board.write(b"\rtelemetry\r")
            time.sleep(1)
            status = board.read_all()
            if b"MQTT online, mode event" in status:
                try:
                    preflight()
                    break
                except ValueError as error:
                    if "heartbeat" not in str(error):
                        raise
            if time.monotonic() > deadline or b"mode periodic" in status or b"mode compare" in status:
                raise ValueError("Device must be online and in event mode. Close Minicom first.")
            print("Waiting for event mode and sensor warm-up...", flush=True)
            time.sleep(4)
        print(f"Get into position now. Recording starts in {settle} s.", flush=True)
        time.sleep(settle)
        preflight()
        with path.open("xb") as out:
            sub = subprocess.Popen(["mosquitto_sub", "-h", match[1], "-p", "1884",
                                    "-q", "1", "-R", "-t", "pods/pod-01/raw"],
                                   env=dict(os.environ, XDG_CONFIG_HOME=str(CONFIG)), stdout=out)
            try:
                time.sleep(1)
                if sub.poll() is not None:
                    raise ValueError("MQTT subscriber could not start.")
                board.reset_input_buffer()
                board.write(b"telemetry compare\r")
                print("Recording for 60 s. Keep the chosen condition unchanged.", flush=True)
                start = time.monotonic()
                log = b""
                while time.monotonic() - start < 70:
                    log += board.read(512)
                    if b"Returning to event mode" in log:
                        break
                    if b"cancelled" in log or time.monotonic() - start > 5 and not path.stat().st_size:
                        raise ValueError("Capture interrupted or no raw messages received.")
                else:
                    raise ValueError("Comparison did not finish. Exclude this capture.")
            finally:
                # The firmware also returns to events automatically at 60 s.
                sub.terminate()
                sub.wait(timeout=5)
                board.write(b"telemetry event\r")
    return log.decode(errors="replace")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("condition", choices=SCENARIOS)
    parser.add_argument("--port", default="/dev/ttyUSB0")
    args = parser.parse_args()
    preflight()
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "replay"
        compile_detector(binary)
        run = HERE / "runs" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run.mkdir(parents=True, mode=0o700)
        print("Saving in", run, flush=True)
        raw = run / "raw.jsonl"
        log = capture(args.port, raw, 1 if args.condition == "unlabelled" else 15)
        print("\aFinished. You can move now.")
        totals = re.search(r"Periodic: .*?Returning to event mode", log, re.S)
        if totals:
            print(totals[0])
            (run / "traffic.txt").write_text(totals[0])
        rows = samples(raw.read_text().splitlines())
        replay(rows, binary)
        label = "UNLABELLED"
        if args.condition != "unlabelled":
            answer = input(f"Was the condition '{args.condition}' true for the whole minute? [y/N] ")
            if answer.strip().lower() in ("y", "yes"):
                label = SCENARIOS[args.condition]
        usable = summarize(rows, label)
        for row in rows:
            row.update(condition=args.condition, ground_truth=label, capture_ok=usable)
        with (run / "samples.csv").open("w", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError, sqlite3.Error) as error:
        raise SystemExit(f"Trial stopped. {error}")
