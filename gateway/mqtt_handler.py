"""Receive ESP32 reports over MQTT and evaluate bookings for Pod 01.

Validate incoming reports, track their freshness and build a continuous
interval of confirmed vacancy. Keep checking deadlines during silence
so bookings can end even when the device stops reporting.
"""

import argparse
import fcntl
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import re
import time

import paho.mqtt.client as mqtt

import timers
from booking import MAX_GAP, MIN_ABSENCE, advance
from database import open_database, parse_calendar_args, record

KINDS = ("occupancy", "heartbeat", "diagnostics")
TOPICS = [f"pods/pod-01/{kind}" for kind in KINDS]
DEMO_TOPICS = [f"pods/pod-01/demo/{kind}" for kind in KINDS]
STATES = ("WAITING", "CHECKING", "OCCUPIED", "POSSIBLY_VACANT", "VACANT")
STALE_SECONDS = 30


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON field")
    return result


def decode(topic, payload, topics=TOPICS):
    """Match send_sample() in firmware/src/communication/telemetry.c."""
    if topic not in topics or len(payload) > 384:
        raise ValueError("unexpected topic or payload size")
    sample = json.loads(payload.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(sample, dict) or sample.get("device_id") != "pod-01":
        raise ValueError("expected pod-01")
    boot = sample.get("boot_id")
    if not isinstance(boot, str) or not re.fullmatch("[0-9a-f]{16}", boot):
        raise ValueError("invalid boot_id")
    if sample.get("occupancy") not in STATES:
        raise ValueError("invalid occupancy")
    if sample.get("sensor_health") not in ("OK", "DEGRADED", "FAILED"):
        raise ValueError("invalid sensor_health")
    for field in ("sequence", "uptime_ms", "quiet_ms"):
        # In Python, isinstance(True, int) is true. A JSON boolean is invalid here.
        if type(sample.get(field)) is not int or not 0 <= sample[field] < 2**63:
            raise ValueError(f"invalid {field}")
    if not 1 <= sample["sequence"] < 2**32 or sample["quiet_ms"] > sample["uptime_ms"]:
        raise ValueError("invalid sequence or quiet time")
    return sample


class Gateway:
    def __init__(self, db, grace_seconds=None, *, quick_demo=False):
        self.grace_seconds = grace_seconds or 30
        self.topics = DEMO_TOPICS if quick_demo else TOPICS
        self.min_absence = MIN_ABSENCE
        self.settings = None
        self.reported_timers = None
        self.retry_at = 0
        self.db = db
        self.last_seen = None
        self.vacancy = self.absence = None
        self.last_received = None
        self.previous_state = None
        self.sequence = None
        self.boot = None
        self.clock_offset = None
        self.occupancy = "UNKNOWN"

        if quick_demo:
            timers.initialize(db)
            self.settings = timers.load(db)
            if grace_seconds is not None:
                self.settings = replace(self.settings, grace=grace_seconds)
                timers.save(db, self.settings)
            self.refresh_timers()

    def refresh_timers(self):
        if self.settings is None:
            return
        saved = timers.load(self.db)
        if saved.board != self.settings.board:
            self.invalidate("Waiting for updated ESP32 timers")
            self.retry_at = 0
        self.settings = saved
        self.grace_seconds = saved.grace
        self.min_absence = timedelta(seconds=saved.absence)

    def sync_timers(self, client):
        # Non-retained, sent only on the demo control topic. A broker PUBACK
        # would not tell us whether the sensor loop applied the request.
        if self.settings is None or self.reported_timers == self.settings.board:
            return
        now = time.monotonic()
        if now >= self.retry_at:
            client.publish(timers.CONTROL_TOPIC, self.settings.command(), qos=0, retain=False)
            self.retry_at = now + 5

    def invalidate(self, reason):
        self.last_seen = None
        self.occupancy = "UNKNOWN"
        self.vacancy = self.absence = None
        logging.warning("%s | occupancy=UNKNOWN", reason)

    def check_timeout(self, now):
        if self.last_seen is not None and now - self.last_seen >= STALE_SECONDS:
            self.invalidate("STALE: no fresh telemetry for 30 s")

    def tick(self, *, now=None):
        self.refresh_timers()
        now = now or datetime.now(timezone.utc)
        self.check_timeout(time.monotonic())
        for number, old, new in advance(self.db, self.occupancy, self.grace_seconds,
                                        now=now, vacancy=self.vacancy, absence=self.absence,
                                        min_absence=self.min_absence):
            if new == "CHECKED_IN":
                # Discard any quiet time observed before this check-in.
                self.absence = (now, now)
            logging.info("Reservation #%d | %s -> %s | occupancy=%s",
                         number, old, new, self.occupancy)

    def receive(self, topic, payload, retained=False, *, received_at=None):
        received_at = received_at or datetime.now(timezone.utc)
        now = time.monotonic()
        self.check_timeout(now)
        if retained:
            logging.warning("Ignored retained message")
            return
        try:
            sample = decode(topic, payload, self.topics)
            if self.settings is not None:
                reported = timers.reported(sample)
        except ValueError as error:
            self.vacancy = self.absence = None
            logging.warning("Ignored %s | %s", topic, error)
            return

        # Compare elapsed time on both clocks. Absolute ESP32 time is unavailable.
        offset = now - sample["uptime_ms"] / 1000
        delay = 0
        if sample["boot_id"] == self.boot:
            delay = offset - self.clock_offset
            if delay >= STALE_SECONDS:
                self.vacancy = self.absence = None
                logging.warning("Ignored delayed sample")
                return
            offset = min(offset, self.clock_offset)

        if not record(self.db, topic, sample, received_at.isoformat()):
            logging.warning("Ignored duplicate, out-of-order sample or old boot")
            return

        if self.settings is not None:
            self.refresh_timers()
            self.reported_timers = reported
            timers.feedback(self.db, received_at, reported)
            # Original quick-demo firmware always uses the Quick demo preset.
            # Do not let an old or mismatched timing interval authorize release.
            if (reported or timers.QUICK.board) != self.settings.board:
                self.invalidate("ESP32 timers differ from developer settings")
                return

        state = sample["occupancy"]
        health = sample["sensor_health"]
        heartbeat = topic == self.topics[1]
        continuous = False
        if (self.last_seen is not None and self.boot == sample["boot_id"]
                and sample["sequence"] == self.sequence + 1):
            elapsed = now - self.last_seen
            interval = (received_at - self.last_received).total_seconds()
            continuous = (0 < elapsed < MAX_GAP.total_seconds()
                          and 0 < interval < MAX_GAP.total_seconds()
                          and abs(interval - elapsed) < 1 and abs(delay) <= 2)

        # No-shows require confirmed vacancy for the entire arrival window.
        # A state announcement can be the first message after a reconnect.
        healthy = health == "OK" and abs(delay) <= 2
        if healthy and state == "VACANT":
            first = self.vacancy[0] if continuous and heartbeat and self.vacancy else received_at
            self.vacancy = (first, received_at)
        else:
            self.vacancy = None

        # After check-in, quiet time includes the detector's confirmation
        # period. Only forward transitions toward vacancy preserve the window.
        transition = topic == self.topics[0] and (self.previous_state, state) in (
            ("OCCUPIED", "POSSIBLY_VACANT"), ("POSSIBLY_VACANT", "VACANT"),
            ("OCCUPIED", "VACANT"))
        if healthy and state in ("OCCUPIED", "POSSIBLY_VACANT", "VACANT"):
            first = received_at
            returned = state == "OCCUPIED" and self.previous_state != "OCCUPIED"
            if self.absence and continuous and (heartbeat or transition) and not returned:
                first = self.absence[0]
                # A brief movement can reset quiet_ms between heartbeats.
                if sample["quiet_ms"] < (received_at - first).total_seconds() * 1000:
                    first = received_at - timedelta(milliseconds=sample["quiet_ms"])
            self.absence = (first, received_at)
        else:
            self.absence = None
        self.last_received = received_at
        self.previous_state = state
        self.sequence = sample["sequence"]
        self.boot = sample["boot_id"]
        self.clock_offset = offset
        self.last_seen = now
        # Keep the original reading in SQLite even if it is inconclusive.
        self.occupancy = state if health == "OK" and state in ("OCCUPIED", "VACANT") else "UNKNOWN"
        logging.info("%s #%d | reported=%s health=%s occupancy=%s",
                     topic, sample["sequence"], state, health, self.occupancy)


def on_connect(client, gateway, flags, reason, properties):
    if reason.is_failure:
        raise ConnectionError(f"MQTT connection refused: {reason}")
    gateway.retry_at = 0
    gateway.reported_timers = None
    rc, _ = client.subscribe([(topic, 1) for topic in gateway.topics])
    if rc != mqtt.MQTT_ERR_SUCCESS:
        raise ConnectionError(mqtt.error_string(rc))


def on_subscribe(client, gateway, mid, reasons, properties):
    if any(reason.is_failure for reason in reasons):
        raise ConnectionError("Subscription denied. Check topics.acl")
    logging.info("Subscribed to pod-01 | waiting for live telemetry")


def on_message(client, gateway, msg):
    gateway.receive(msg.topic, msg.payload, msg.retain)


def run(gateway, host, password):
    # Keep MQTT callbacks and SQLite on one thread. Wake every second even
    # when the broker has no messages so silence can trigger a timeout.
    while True:
        gateway.tick()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, userdata=gateway)
        client.username_pw_set("gateway", password)
        client.on_connect = on_connect
        client.on_subscribe = on_subscribe
        client.on_message = on_message
        try:
            client.connect(host, 1884, keepalive=30)
            while True:
                rc = client.loop(timeout=1)
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    raise ConnectionError(mqtt.error_string(rc))
                gateway.tick()
                if client.is_connected():
                    gateway.sync_timers(client)
        except OSError as error:
            gateway.invalidate(f"MQTT unavailable ({error}). Retrying in 5 s")
        finally:
            client.disconnect()
        for _ in range(5):
            gateway.tick()
            time.sleep(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grace-seconds", type=int,
                        help="Arrival grace in seconds (default 30, overrides saved demo grace)")
    args = parse_calendar_args(parser)
    if args.grace_seconds is not None and args.grace_seconds <= 0:
        parser.error("--grace-seconds must be positive")
    if args.quick_demo and args.grace_seconds and args.grace_seconds > 3600:
        parser.error("Developer grace must be at most 3600 seconds")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "smart-pod-demo"
    try:
        conf = (config / "broker.conf").read_text()
        listener = re.search(r"^listener 1884 (\S+)$", conf, re.MULTILINE)
        password = (config / "gateway.key").read_text().strip()
    except OSError as error:
        parser.error(f"{error}. Start mqtt-demo.sh first")
    if not listener or not password:
        parser.error("Missing listener or gateway password. Check mqtt-demo.sh")
    # Only one process may advance bookings for this database.
    owner = args.db.open("ab")
    try:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        parser.error("Gateway already running for this database. Stop it first.")
    db = open_database(args.db)
    try:
        logging.info("Broker %s:1884 | database=%s | occupancy=UNKNOWN", listener[1], args.db)
        if args.quick_demo:
            logging.info("Developer controls enabled | demo MQTT topics only")
        run(Gateway(db, args.grace_seconds, quick_demo=args.quick_demo), listener[1], password)
    except KeyboardInterrupt:
        logging.info("Gateway stopped")
    finally:
        db.close()


if __name__ == "__main__":
    main()
