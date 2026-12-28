#!/usr/bin/env python3
"""Launch the local Smart Pod demo from one terminal.

Reuse the configured MQTT broker or start it if needed. Run the subscriber
and dashboard as separate processes sharing one SQLite database. On exit,
stop only the processes started by this launcher.
"""

import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import time

from database import parse_calendar_args

ROOT = Path(__file__).resolve().parent
PYTHON = ROOT / ".venv/bin/python"
CONFIG = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "smart-pod-demo"


def listening(host, port):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--grace-seconds", type=int)
    args = parse_calendar_args(parser)
    conf = CONFIG / "broker.conf"
    if not conf.exists():
        parser.error("First run mqtt-demo.sh with your laptop Wi-Fi IP to configure the broker.")
    host = next((line.split()[2] for line in conf.read_text().splitlines()
                 if line.startswith("listener 1884 ")), None)
    if not host or not PYTHON.exists() or (args.grace_seconds is not None and args.grace_seconds <= 0):
        parser.error("Check broker.conf, gateway/.venv and the positive grace period.")
    if listening("127.0.0.1", args.port):
        parser.error("Dashboard port already in use. Stop the old dashboard first.")
    # Check that the stored address is still assigned before rewriting anything.
    with socket.socket() as check:
        try:
            check.bind((host, 0))
        except OSError:
            parser.error(f"{host} unavailable. Check laptop Wi-Fi and firmware broker address.")
    children = []

    def launch(*cmd, quiet=False):
        child = subprocess.Popen(cmd, cwd=ROOT, start_new_session=True,
                                 stdout=subprocess.DEVNULL if quiet else None)
        children.append(child)
        return child

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        if not listening(host, 1884):
            broker = launch("bash", "mqtt-demo.sh", host, quiet=True)
            for _ in range(80):
                if broker.poll() is not None:
                    raise SystemExit("Broker startup failed")
                if listening(host, 1884):
                    break
                time.sleep(0.1)
            else:
                raise SystemExit("Broker startup timed out")
        else:
            print("Reusing existing broker", flush=True)
        calendar = ["--quick-demo"] if args.quick_demo else ["--db", args.db.resolve()]
        grace = ["--grace-seconds", str(args.grace_seconds)] if args.grace_seconds else []
        launch(PYTHON, "mqtt_handler.py", *grace, *calendar)
        launch(PYTHON, "app.py", *calendar, "--port", str(args.port))
        while True:
            for child in children:
                if child.poll() is not None:
                    raise SystemExit(f"{child.args[1]} exited. Stopping demo.")
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping demo")
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()


if __name__ == "__main__":
    main()
