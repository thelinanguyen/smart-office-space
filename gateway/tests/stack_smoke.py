"""Exercise demo startup, shutdown and recovery on the laptop.

Use temporary databases and local services to simulate an ESP32 restart
and a broker interruption. These tests require Mosquitto and free loopback
ports 1884 and 5059.
"""

import os
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.request import urlopen

from mqtt_smoke import process, wait_for
from test_gateway import TOPIC, message


def test_stack(tmp_path):
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        check.bind(("127.0.0.1", 1884))
    config = tmp_path / "smart-pod-demo"
    config.mkdir()
    (config / "broker.conf").write_text("listener 1884 127.0.0.1\n")
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path))
    db = tmp_path / "demo.db"
    log = tmp_path / "stack.log"
    url = "http://127.0.0.1:5059/live"
    with process([sys.executable, "start.py", "--db", db, "--port", "5059"], log, env) as stack:
        wait_for(stack, log, "Subscribed")
        wait_for(stack, log, "Running on")
        pub_env = dict(env, XDG_CONFIG_HOME=str(config))
        def publish(data):
            subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-p", "1884",
                            "-q", "1", "-t", TOPIC, "-s"], input=data, env=pub_env,
                           check=True, timeout=5)

        publish(message())
        wait_for(stack, log, "reported=OCCUPIED")
        with urlopen(url, timeout=3) as page:
            assert b"<strong>Occupied</strong>" in page.read()
        # Simulate device restart and verify that the browser sees the new state.
        publish(message(boot_id="1234567890abcdef", sequence=1, occupancy="CHECKING"))
        wait_for(stack, log, "reported=CHECKING")
        with urlopen(url, timeout=3) as page:
            assert b"<strong>Checking</strong>" in page.read()
    conn = sqlite3.connect(db)
    assert conn.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0] == 2
    conn.close()
    for port in (1884, 5059):
        with socket.socket() as probe:
            assert probe.connect_ex(("127.0.0.1", port)) != 0


def test_broker_recovery(tmp_path):
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        check.bind(("127.0.0.1", 1884))
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path))
    config = tmp_path / "smart-pod-demo"
    db = tmp_path / "recovery.db"
    log = tmp_path / "gateway.log"
    broker_log = tmp_path / "broker.log"
    # Manage the broker separately so it can fail without stopping the gateway.
    with process(["bash", "mqtt-demo.sh"], broker_log, env) as broker:
        wait_for(broker, broker_log, "MQTT test passed")
        with process([sys.executable, "mqtt_handler.py", "--db", db], log, env) as gateway:
            wait_for(gateway, log, "Subscribed")
            def publish(n):
                subprocess.run(["mosquitto_pub", "-h", "127.0.0.1", "-p", "1884",
                                "-q", "1", "-t", TOPIC, "-s"], input=message(sequence=n),
                               env=dict(env, XDG_CONFIG_HOME=str(config)), check=True, timeout=5)
            publish(5)
            wait_for(gateway, log, "#5 | reported=OCCUPIED")
            broker.terminate()
            broker.wait(timeout=5)
            wait_for(gateway, log, "Retrying in 5 s | occupancy=UNKNOWN")
            with process(["bash", "mqtt-demo.sh"], tmp_path / "restart.log", env) as restarted:
                wait_for(restarted, tmp_path / "restart.log", "MQTT test passed")
                deadline = time.monotonic() + 12
                while log.read_text().count("Subscribed") < 2:
                    assert time.monotonic() < deadline, log.read_text()
                    time.sleep(0.1)
                publish(6)
                wait_for(gateway, log, "#6 | reported=OCCUPIED")
