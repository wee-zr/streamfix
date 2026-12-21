#!/bin/sh
# Serve only the static browser player on the Mac's private Wi-Fi address.
set -eu
cd "$(dirname "$0")"
python=.venv/bin/python
if [ ! -x "$python" ]; then python=python3; fi
exec "$python" -I - <<'PY'
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import pathlib
import subprocess

def address():
    ports = subprocess.getoutput("/usr/sbin/networksetup -listallhardwareports").splitlines()
    for i, line in enumerate(ports[:-1]):
        if "Wi-Fi" in line or "AirPort" in line or "WLAN" in line:
            device = ports[i+1].split()[-1]
            result = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", device],
                                    capture_output=True, text=True)
            if result.returncode == 0:
                ip = ipaddress.IPv4Address(result.stdout.strip())
                if any(ip in ipaddress.ip_network(net) for net in
                       ("192.168.0.0/16", "172.16.0.0/12", "10.0.0.0/8")):
                    return str(ip)
    raise SystemExit("Bitte den Mac mit einem privaten WLAN verbinden und erneut starten.")

class Player(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

if not pathlib.Path("web/index.html").is_file():
    raise SystemExit("Der Ordner web fehlt neben iPhone.command.")
with ThreadingHTTPServer((address(), 0), partial(Player, directory="web")) as server:
    host, port = server.server_address
    print("\nAm iPhone im selben WLAN in Safari öffnen und auf „Live hören“ tippen.\n")
    print(f"    v3          http://{host}:{port}/")
    print(f"    Test v4.1   http://{host}:{port}/test/\n")
    print("Nur im vertrauten WLAN verwenden. Ctrl+C beendet die Freigabe.\n", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
PY
