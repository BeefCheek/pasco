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


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            with open(os.path.join(HERE, "live.html"), "rb") as f:
                return self._send(f.read(), "text/html; charset=utf-8")
        if path == "/places":
            return self._send(json.dumps(places()).encode(), "application/json")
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
