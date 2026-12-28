"""Exercise demo startup, shutdown and recovery on the laptop.

Use temporary databases and local services to simulate an ESP32 restart
and a broker interruption. These tests require Mosquitto and free loopback
ports 1884 and 5059.
"""

from http.cookiejar import CookieJar
import os
from queue import Queue
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, urlopen

import paho.mqtt.client as mqtt

import timers
from mqtt_handler import DEMO_TOPICS
from mqtt_smoke import ROOT, process, wait_for
from test_gateway import TOPIC, message


def test_developer_timer_round_trip(tmp_path):
    """Use a temporary filming calendar and a simulated pod on loopback."""
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        check.bind(("127.0.0.1", 1884))
    for source in [*ROOT.glob("*.py"), ROOT / "mqtt-demo.sh"]:
        shutil.copy(source, tmp_path)
    shutil.copytree(ROOT / "templates", tmp_path / "templates")
    (tmp_path / ".venv").symlink_to(ROOT / ".venv")
    config = tmp_path / "smart-pod-demo"
    config.mkdir()
    (config / "broker.conf").write_text("listener 1884 127.0.0.1\n")
    env = dict(os.environ, XDG_CONFIG_HOME=str(tmp_path))
    log = tmp_path / "stack.log"
    url = "http://127.0.0.1:5059/developer"
    browser = build_opener(HTTPCookieProcessor(CookieJar()))
    cmd = [sys.executable, tmp_path / "start.py", "--developer", "--port", "5059"]
    with process(cmd, log, env) as stack:
        wait_for(stack, log, "Subscribed")
        wait_for(stack, log, "Running on")
        commands = Queue()
        pod = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        pod.username_pw_set("pod-01", (config / "pod-01.key").read_text().strip())
        pod.on_connect = lambda c, *args: c.subscribe(timers.CONTROL_TOPIC)
        pod.on_message = lambda c, user, msg: commands.put(msg.payload)
        pod.connect("127.0.0.1", 1884)
        pod.loop_start()
        try:
            pod.publish(DEMO_TOPICS[0], message(timers=[20, 60, 1]), qos=1).wait_for_publish(3)
            wait_for(stack, log, "reported=OCCUPIED")
            with browser.open(url, timeout=3) as page:
                token = re.search('name="token" value="([^"]+)"', page.read().decode())[1]
            body = urlencode(dict(token=token, vacancy=90, green=120,
                                  grace=15, absence=100, on_vacancy=0)).encode()
            with browser.open(url, data=body, timeout=3) as page:
                assert b"Waiting for confirmation" in page.read()
            command = commands.get(timeout=7)
            if command == timers.QUICK.command():
                command = commands.get(timeout=7)
            assert command == timers.Timers(90, 15, 100, 120, False).command()
            pod.publish(DEMO_TOPICS[0], message(sequence=6, uptime_ms=70000,
                        timers=[90, 120, 0], occupancy="CHECKING"), qos=1).wait_for_publish(3)
            wait_for(stack, log, "reported=CHECKING")
            with browser.open(url + "/status", timeout=3) as page:
                assert b"ESP32 confirmed" in page.read()
        finally:
            pod.disconnect()
            pod.loop_stop()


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
