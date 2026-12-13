"""
live.py — the MPR121's electrodes live in a web page, to check wires and hands.

    python3 live.py            # then open http://<pi>:8090 (phone or computer)

Runs beside the bridge: it only reads the chip, and sets it up only if nothing
has. Read-only page, meant to be started by hand, not at boot.
"""

from __future__ import annotations

import collections
import fcntl
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mpr121 import I2C_SLAVE, MPR121

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8090
RATE = 40.0
samples: collections.deque = collections.deque(maxlen=int(RATE * 30))  # (seq, 12 values)
sound = {"gate": None, "level": None}


def places() -> list[dict]:
    """The electrodes in the order of the sculpture, with their names."""
    with open(os.path.join(HERE, "..", "settings.json")) as f:
        t = json.load(f)["trajectory"]
    names = ["bas 1", "bas 2", "haut 1", "haut 2"]
    rows = []

    def patte(i):
        for k, z in enumerate(t["groups"][i]):
            rows.append({"e": z, "group": f"Patte {i + 1}",
                         "name": names[k] if len(t["groups"][i]) == 4 else f"zone {k + 1}"})
    patte(0)
    rows.extend({"e": z, "group": "Transition", "name": "entre les pattes"} for z in t.get("centre", []))
    patte(1)
    used = {r["e"] for r in rows}
    for r in rows:
        if r["e"] in t["ignored_zones"]:
            r["name"] += " (muette)"
    rows.extend({"e": z, "group": "Libres", "name": "non utilisée"} for z in range(12) if z not in used)
    return rows


def attach() -> MPR121:
    d = MPR121.__new__(MPR121)
    d.address = 0x5A
    d.fd = os.open("/dev/i2c-1", os.O_RDWR)
    fcntl.ioctl(d.fd, I2C_SLAVE, d.address)
    if not d._r(0x5E, 1)[0] & 0x0F:  # stopped: nobody has set it up since power-on
        d._setup()
        time.sleep(0.5)
    return d


def read_forever():
    dev, seq = None, 0
    while True:
        try:
            dev = dev or attach()
            seq += 1
            samples.append((seq, dev.filtered()))
            time.sleep(1 / RATE)
        except OSError:
            dev = None
            time.sleep(0.5)


def sound_forever():
    while True:
        for k in sound:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:5678/rnbo/inst/0/messages/out/{k}",
                                            timeout=1) as r:
                    v = json.load(r)["VALUE"]
                sound[k] = v[0] if isinstance(v, list) else v
            except (OSError, ValueError, KeyError, IndexError):
                sound[k] = None
        time.sleep(0.25)


SERVICES = ("rnbooscquery", "pasco-v2-bridge", "pasco-v2-health", "pasco-v2-ir")


def health() -> dict:
    """The Pi's state for the page's health strip; anything unreadable is None."""
    def run(*cmd):
        try:
            return subprocess.run(cmd, capture_output=True, text=True, timeout=3).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def rnbo(path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:5678/rnbo/jack/info/{path}", timeout=1) as r:
                return json.load(r)["VALUE"]
        except (OSError, ValueError, KeyError):
            return None
    h: dict = {}
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            h["temp"] = int(f.read()) / 1000
    except (OSError, ValueError):
        h["temp"] = None
    t = run("vcgencmd", "get_throttled").partition("=")[2]
    h["throttled"] = int(t, 16) if t else None  # bits 0-3 now, 16-19 since boot
    h["load"] = os.getloadavg()[0]
    try:
        with open("/proc/meminfo") as f:
            m = {l.split(":")[0]: int(l.split()[1]) for l in f}
        h["mem"] = 100 * (1 - m["MemAvailable"] / m["MemTotal"])
        with open("/proc/uptime") as f:
            h["uptime"] = float(f.read().split()[0])
    except (OSError, KeyError, ValueError):
        h["mem"] = h["uptime"] = None
    du = shutil.disk_usage("/")
    h["disk"] = 100 * du.used / du.total
    h["dsp"], h["xruns"] = rnbo("cpu_load"), rnbo("xrun_count")
    h["tailscale"] = run("tailscale", "ip", "-4") or None
    h["services"] = {s: run("systemctl", "is-active", s) for s in SERVICES}
    return h


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            with open(os.path.join(HERE, "live.html"), "rb") as f:
                return self._send(f.read(), "text/html; charset=utf-8")
        if path == "/places":
            return self._send(json.dumps(places()).encode(), "application/json")
        if path == "/health":
            return self._send(json.dumps(health()).encode(), "application/json")
        if path == "/data":
            since = int(query) if query.isdigit() else 0
            rows = list(samples)
            if rows and since > rows[-1][0]:
                since = 0  # this program was restarted
            return self._send(json.dumps({"rows": [r for r in rows if r[0] > since],
                                          "sound": sound}).encode(), "application/json")
        self.send_error(404)

    def _send(self, body: bytes, kind: str):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=read_forever, daemon=True).start()
    threading.Thread(target=sound_forever, daemon=True).start()
    print(f"live: http://0.0.0.0:{PORT}", flush=True)
    ThreadingHTTPServer(("", PORT), Page).serve_forever()
