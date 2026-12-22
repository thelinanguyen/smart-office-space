"""Test MQTT delivery and the silence timeout with a local broker.

Send invalid, valid and duplicate messages and check what reaches SQLite.
The test uses temporary credentials and a separate database. It needs
Mosquitto and a free loopback port 1884.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from test_gateway import TOPIC, message

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def process(args, log, env):
    with log.open("w") as output:
        child = subprocess.Popen(args, cwd=ROOT, env=env, stdout=output, stderr=output)
        try:
            yield child
        finally:
            child.terminate()
            child.wait(timeout=5)


def wait_for(child, log, text, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and child.poll() is None:
        if text in log.read_text():
            return
        time.sleep(0.1)
    raise AssertionError(log.read_text())


def test_mqtt(tmp_path):
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path))
    broker_log, gateway_log = tmp_path / "broker.log", tmp_path / "gateway.log"
    db = tmp_path / "test.db"
    with process(["bash", "mqtt-demo.sh"], broker_log, env) as broker:
        wait_for(broker, broker_log, "MQTT test passed")
        with process([sys.executable, "mqtt_handler.py", "--db", db], gateway_log, env) as gateway:
            wait_for(gateway, gateway_log, "Subscribed")
            pub_env = dict(env, XDG_CONFIG_HOME=str(tmp_path / "smart-pod-demo"))
            for payload in [b"bad", message(), message()]:
                subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-p", "1884",
                                "-q", "1", "-t", TOPIC, "-s"], input=payload, env=pub_env,
                               check=True, timeout=5)
            wait_for(gateway, gateway_log, "Ignored duplicate")
            wait_for(gateway, gateway_log, "STALE:", timeout=34)
            print(gateway_log.read_text())
            conn = sqlite3.connect(db)
            assert conn.execute("SELECT occupancy FROM telemetry").fetchall() == [("OCCUPIED",)]
            conn.close()
