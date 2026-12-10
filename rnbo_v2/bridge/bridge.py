"""
bridge.py — multirémine (or a fake hand) -> trajectories -> RNBO parameters.

    python3 bridge.py --sim tour                      # fake hand, to Max on this Mac
    python3 bridge.py --serial /dev/ttyACM0 --pi      # the board, to the runner on the Pi
    python3 bridge.py --sim sweep --print             # just look at the numbers

Every trajectory value is sent as an OSC float to <prefix>/<name>, e.g.
/rnbo/inst/0/params/g1_presence 0.53. The RNBO runner on the Pi takes that
address as is; the Max patch on the Mac listens to the same addresses
(pasco_v2.maxpat, [udpreceive 7410]).

The interactions chosen in settings.json ("interactions": "base", "complet"
or amounts) are sent as x_interval, x_filter, x_mirror, x_handover during the
first seconds only, so they can still be tried from the runner's web page;
to keep a choice, write it in settings.json.

Serial rows come from the multirémine firmware: 12 tab-separated integers per
line. Log lines ("[stuck] key 3", "calibrating...") and short rows are skipped,
never sent shifted.

No dependency except pyserial for --serial (pip install pyserial).
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import interactions  # noqa: E402
from sim import SCENARIO_LENGTH, frame, scenario_hands  # noqa: E402
from trajectory import STATES, Settings, Trajectory  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SETTINGS = os.path.join(HERE, "..", "settings.json")


# -- OSC (just what we need: one float per message) ---------------------------
def _osc_string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return b + b"\0" * (-len(b) % 4)


def osc_message(address: str, value: float) -> bytes:
    return _osc_string(address) + _osc_string(",f") + struct.pack(">f", float(value))


class OscOut:
    def __init__(self, host: str, port: int, prefix: str):
        self.addr = (host, port)
        self.prefix = prefix.rstrip("/")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.last: dict[str, float] = {}
        self.last_full = 0.0

    def send(self, params: dict[str, float], now: float, min_change: float = 0.002):
        # Send what changed, and everything once a second (a late listener catches up).
        full = now - self.last_full > 1.0
        if full:
            self.last_full = now
        for k, v in params.items():
            if full or abs(v - self.last.get(k, 1e9)) >= min_change:
                self.sock.sendto(osc_message(f"{self.prefix}/{k}", v), self.addr)
                self.last[k] = v


# -- serial -------------------------------------------------------------------
def parse_row(line: bytes, num_zones: int) -> list[int] | None:
    try:
        vals = [int(v) for v in line.decode().split()]
    except (UnicodeDecodeError, ValueError):
        return None  # a log line from the board
    if len(vals) < num_zones:
        return None  # a short row would shift the zones
    return vals[:num_zones]


def serial_rows(device: str, num_zones: int):
    import serial  # pyserial

    with serial.Serial(device, 115200, timeout=1) as ser:
        while True:
            row = parse_row(ser.readline().strip(), num_zones)
            if row is not None:
                yield time.monotonic(), row


def sim_rows(scenario: str, settings: Settings, rate: float = 60.0, loop: bool = True):
    length = SCENARIO_LENGTH[scenario]
    t0 = time.monotonic()
    while True:
        now = time.monotonic()
        t = now - t0
        if t > length:
            if not loop:
                return
            t0, t = now, 0.0
        yield now, frame(scenario_hands(scenario, t), settings.groups, settings.num_zones)
        time.sleep(1.0 / rate)


# -- main ---------------------------------------------------------------------
def load_settings(path: str) -> tuple[Settings, dict]:
    with open(path) as f:
        d = json.load(f)
    return Settings.from_dict(d.get("trajectory", {})), d


def main(argv=None):
    p = argparse.ArgumentParser(description="multirémine -> trajectories -> RNBO params")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial", help="board serial device, e.g. /dev/ttyACM0")
    src.add_argument("--sim", choices=sorted(SCENARIO_LENGTH), help="fake hand scenario")
    p.add_argument("--settings", default=DEFAULT_SETTINGS)
    p.add_argument("--pi", action="store_true", help="send to the RNBO runner on this Pi")
    p.add_argument("--host", help="OSC host (default: settings osc.max_host)")
    p.add_argument("--port", type=int, help="OSC port (default: settings osc.max_port)")
    p.add_argument("--print", action="store_true", help="print the values, ~5 times a second")
    p.add_argument("--once", action="store_true", help="--sim: play the scenario once")
    p.add_argument("--interactions", help="preset name, overrides settings.json (e.g. base)")
    args = p.parse_args(argv)

    settings, raw = load_settings(args.settings)
    osc = raw.get("osc", {})
    if args.pi:
        host, port = "127.0.0.1", osc.get("pi_port", 1234)
    else:
        host, port = osc.get("max_host", "127.0.0.1"), osc.get("max_port", 7410)
    host, port = args.host or host, args.port or port
    out = OscOut(host, port, osc.get("prefix", "/rnbo/inst/0/params"))
    choice = args.interactions if args.interactions else raw.get("interactions")
    amounts = interactions.resolve(choice, raw.get("interaction_presets"))
    static = interactions.as_params(amounts)

    tr = Trajectory(settings)
    rows = serial_rows(args.serial, settings.num_zones) if args.serial \
        else sim_rows(args.sim, settings, loop=not args.once)
    print(f"bridge: {'serial ' + args.serial if args.serial else 'sim ' + args.sim}"
          f" -> osc {host}:{port}", file=sys.stderr)
    print("bridge: interactions " + ", ".join(f"{k} {v:g}" for k, v in amounts.items()), file=sys.stderr)
    last_print = 0.0
    t_start = None
    for now, row in rows:
        t_start = now if t_start is None else t_start
        params = tr.update(row, now)
        # The interaction amounts go out with the first full sends (3 s), then never again.
        out.send(params | static if now - t_start < 3.0 else params, now)
        if args.print and now - last_print > 0.2:
            last_print = now
            parts = []
            for i in range(1, len(settings.groups) + 1):
                g = {k[len(f"g{i}_"):]: v for k, v in params.items() if k.startswith(f"g{i}_")}
                parts.append(f"g{i} {STATES[int(g['state'])]:8s} pres {g['presence']:.2f} "
                             f"appr {g['approach']:+.2f} pos {g['position']:.2f} "
                             f"sweep {g['sweep']:.2f} still {g['still']:.2f} tail {g['tail']:.2f}"
                             f"{' *' if g['lead'] else ''}")
            print(" | ".join(parts) + f" | tog {params['together']:.2f} idle {params['idle']:.2f}")


if __name__ == "__main__":
    main()
