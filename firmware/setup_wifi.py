"""Save a WPA2-Personal profile for the local firmware build."""
from getpass import getpass
import json
import os
from pathlib import Path
import tempfile


def main():
    directory = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "smart-pod-demo"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    name = input("2.4 GHz Wi-Fi name: ")
    key = getpass("WPA2 passphrase (hidden): ")
    if not 1 <= len(name.encode()) <= 32 or not 8 <= len(key.encode()) <= 63:
        raise SystemExit("Expected 1–32 SSID bytes and 8–63 passphrase bytes.")
    if key != getpass("Repeat passphrase: "):
        raise SystemExit("Passphrases differ. Nothing saved.")
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as out:
        json.dump({"ssid": name.encode().hex(), "psk": key.encode().hex()}, out)
    Path(out.name).replace(directory / "wifi.json")
    print("Saved private profile. Rebuild and flash the connected firmware.")


if __name__ == "__main__":
    main()
