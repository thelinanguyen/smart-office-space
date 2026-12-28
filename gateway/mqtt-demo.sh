#!/usr/bin/env bash
# Run a separate, authenticated Mosquitto instance for the local Wi-Fi lab.
set -euo pipefail
umask 077
host=${1:-127.0.0.1}
if ! [[ "$host" =~ ^(127\.0\.0\.1|192\.168\.[0-9]{1,3}\.[0-9]{1,3}|10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]{1,3}\.[0-9]{1,3})$ ]]; then
    echo "Use a private IPv4 address assigned to this laptop." >&2
    exit 1
fi
dir="${XDG_CONFIG_HOME:-$HOME/.config}/smart-pod-demo"
mkdir -p "$dir"
cd "$dir"
chmod 700 .
# Keep credentials outside the repository and off the command line.
for name in pod-01 gateway; do
    if [[ ! -s "$name.key" ]]; then
        openssl rand -hex 16 > "$name.key"
    fi
done
printf 'pod-01:%s\ngateway:%s\n' "$(<pod-01.key)" "$(<gateway.key)" > passwords
mosquitto_passwd -U passwords
cat > topics.acl <<'ACL'
user pod-01
topic write pods/pod-01/#
topic read control/pod-01/demo/timers

user gateway
topic read pods/pod-01/#
topic write control/pod-01/demo/timers
ACL
cat > broker.conf <<CONFIG
listener 1884 $host
allow_anonymous false
password_file passwords
acl_file topics.acl
persistence false
log_dest stdout
CONFIG

# Client tools use their own configuration files, separate from user defaults.
export XDG_CONFIG_HOME="$PWD"
printf '%s\n' '-u pod-01' "-P $(<pod-01.key)" > mosquitto_pub
printf '%s\n' '-u gateway' "-P $(<gateway.key)" > mosquitto_sub
mosquitto -c broker.conf -v &
broker=$!
cleanup() {
    kill "$broker" 2>/dev/null || true
    wait "$broker" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 0' INT TERM
sleep 0.4
kill -0 "$broker" || exit 1
address=(-h "$host" -p 1884)
topic="pods/pod-01/diagnostics"
# Run a real publisher/subscriber exchange before inviting the ESP32 to connect.
mosquitto_sub "${address[@]}" -t "$topic" -C 1 -W 4 > received &
reader=$!
sleep 0.4
mosquitto_pub "${address[@]}" -t "$topic" -m 'broker-test' -q 1
wait "$reader"
grep -qx 'broker-test' received
echo "MQTT test passed on $host:1884. Press Ctrl+C to stop."
wait "$broker"
