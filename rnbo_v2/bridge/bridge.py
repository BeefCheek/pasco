"""
bridge.py — multirémine (or a fake hand) -> trajectories -> RNBO parameters.

    python3 bridge.py --sim tour                      # fake hand, to Max on this Mac
    python3 bridge.py --serial /dev/ttyACM0 --pi      # the multirémine, to the runner on the Pi
    python3 bridge.py --mpr121 --pi                   # an MPR121 on I2C bus 1 (see mpr121.py)
    python3 bridge.py --sim sweep --print             # just look at the numbers

Every trajectory value is sent as an OSC float to <prefix>/<name>, e.g.
/rnbo/inst/0/params/g1_presence 0.53. The RNBO runner on the Pi takes that
address as is; the Max patch on the Mac listens to the same addresses
(pasco_v2.maxpat, [udpreceive 7410]).

The composition chosen in settings.json ("composition": "cristal", ...) picks
the file of each of the patch's four slots (see composition.py). On the Pi the
bridge sets the runner's data refs (/rnbo/inst/0/data_refs/slot_bed ...) and
checks them every few seconds over OSCQuery, so a runner that restarts gets its
sounds back. Each slot's gain and pan go out as <slot>_gain and <slot>_pan.

The interactions chosen in settings.json ("interactions": "base", "complet"
or amounts) are sent as x_interval, x_filter, x_mirror, x_handover during the
first seconds only (and again whenever the runner reloads the sounds), so they can still be tried from the runner's web page;
to keep a choice, write it in settings.json.

Serial rows come from the multirémine firmware: 12 tab-separated integers per
line. Log lines ("[stuck] key 3", "calibrating...") and short rows are skipped,
never sent shifted.

No dependency except pyserial for --serial (pip install pyserial).
"""

from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
import os
import signal
import socket
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import composition  # noqa: E402
import interactions  # noqa: E402
from sim import SCENARIO_LENGTH, frame, scenario_hands  # noqa: E402
from trajectory import STATES, Settings, Trajectory  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SETTINGS = os.path.join(HERE, "..", "settings.json")


# -- OSC (just what we need: one float per message) ---------------------------
def _osc_string(s: str) -> bytes:
    b = s.encode() + b"\0"
    return b + b"\0" * (-len(b) % 4)


def osc_message(address: str, value: float | str) -> bytes:
    if isinstance(value, str):
        return _osc_string(address) + _osc_string(",s") + _osc_string(value)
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

    def send_str(self, address: str, value: str):
        self.sock.sendto(osc_message(address, value), self.addr)


class DataRefs:
    """Keeps the patch's slot buffers on the composition's files.

    With an OSCQuery port (the runner on the Pi) it reads each data ref every
    `every` seconds and sets only those that differ, so a sound is loaded once
    and reloaded only if the runner lost it. Without one (Max) it sends once.
    Returns True from keep() when it (re)loaded something.
    """

    def __init__(self, sock_out: "OscOut", refs: dict[str, str], prefix: str,
                 query_port: int | None = None, every: float = 5.0):
        self.out, self.refs, self.prefix = sock_out, refs, prefix.rstrip("/")
        self.query_port, self.every = query_port, every
        self.next = 0.0
        self.sent_once = False

    def _current(self, name: str) -> str | None:
        url = f"http://127.0.0.1:{self.query_port}{self.prefix}/{urllib.parse.quote(name)}"
        try:
            with urllib.request.urlopen(url, timeout=0.5) as r:
                v = json.load(r).get("VALUE")
        except (OSError, ValueError):
            return None  # no instance loaded yet
        return v[0] if isinstance(v, list) else v

    @staticmethod
    def same(current: str | None, wanted: str) -> bool:
        # The runner shows a file under its datafiles folder by its name only.
        return bool(current) and (current == wanted or wanted.endswith("/" + current))

    def keep(self, now: float) -> bool:
        if now < self.next:
            return False
        self.next = now + self.every
        if self.query_port is None:
            if self.sent_once:
                return False
            self.sent_once = True
            todo = list(self.refs)
        else:
            todo = []
            for name, wanted in self.refs.items():
                cur = self._current(name)
                if cur is None:
                    return False  # no instance (or no such buffer): try again later
                if not self.same(cur, wanted):
                    todo.append(name)
        for name in todo:
            self.out.send_str(f"{self.prefix}/{name}", self.refs[name])
            print(f"bridge: {name} <- {self.refs[name]}", file=sys.stderr)
        return bool(todo)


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
        places = settings.groups + ([settings.centre] if settings.centre else [])
        yield now, frame(scenario_hands(scenario, t), places, settings.num_zones)
        time.sleep(1.0 / rate)


# -- main ---------------------------------------------------------------------
def load_settings(path: str) -> tuple[Settings, dict]:
    with open(path) as f:
        d = json.load(f)
    return Settings.from_dict(d.get("trajectory", {})), d


class Watchdog:
    """Tells systemd we are alive (WatchdogSec in the service). If the loop stops
    (a read that never returns), systemd kills and restarts the bridge, and the
    new one sends nobody-there at once. Does nothing outside systemd."""

    def __init__(self, every: float = 2.0):
        path = os.environ.get("NOTIFY_SOCKET", "")
        self.addr = "\0" + path[1:] if path.startswith("@") else path
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) if path else None
        self.every, self.last = every, -1e9

    def notify(self, msg: str):
        if self.sock:
            try:
                self.sock.sendto(msg.encode(), self.addr)
            except OSError:
                pass

    def alive(self, now: float):
        if now - self.last >= self.every:
            self.last = now
            self.notify("WATCHDOG=1")


def close_sound(out, tr: Trajectory):
    """Nobody there any more, sent a few times as UDP can drop a message."""
    zeros = {k: 0.0 for k in tr.params()}
    for k in range(1, 4):
        out.send(zeros, time.monotonic() + 1e6 * k)  # far ahead each time: sends everything
        time.sleep(0.02)


def main(argv=None):
    p = argparse.ArgumentParser(description="multirémine -> trajectories -> RNBO params")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--serial", help="board serial device, e.g. /dev/ttyACM0")
    src.add_argument("--sim", choices=sorted(SCENARIO_LENGTH), help="fake hand scenario")
    src.add_argument("--mpr121", action="store_true", help="MPR121 on I2C (--i2c-bus, --i2c-address)")
    p.add_argument("--i2c-bus", type=int, default=1)
    p.add_argument("--i2c-address", type=lambda v: int(v, 0), default=0x5A)
    p.add_argument("--settings", default=DEFAULT_SETTINGS)
    p.add_argument("--pi", action="store_true", help="send to the RNBO runner on this Pi")
    p.add_argument("--host", help="OSC host (default: settings osc.max_host)")
    p.add_argument("--port", type=int, help="OSC port (default: settings osc.max_port)")
    p.add_argument("--print", action="store_true", help="print the values, ~5 times a second")
    p.add_argument("--once", action="store_true", help="--sim: play the scenario once")
    p.add_argument("--silence", action="store_true",
                   help="send nobody-there to the patch and exit (systemd runs it when the bridge dies)")
    p.add_argument("--interactions", help="preset name, overrides settings.json (e.g. base)")
    p.add_argument("--composition", help="composition name, overrides settings.json (e.g. souffle)")
    args = p.parse_args(argv)
    if not (args.silence or args.serial or args.sim or args.mpr121):
        p.error("one of the arguments --serial --sim --mpr121 is required")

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
    plan = composition.slot_plan(raw, args.composition)
    static = interactions.as_params(amounts) | composition.as_params(plan)
    prefix = osc.get("prefix", "/rnbo/inst/0/params")
    refs_prefix = prefix.rsplit("/", 1)[0] + "/data_refs"
    if args.pi:
        root, qport = osc.get("pi_datafiles_root", "pasco_v2"), osc.get("pi_query_port", 5678)
    else:
        root, qport = composition.local_loops_dir(HERE), None
    keeper = DataRefs(out, composition.data_refs(plan, root), refs_prefix, qport)

    tr = Trajectory(settings)
    if args.silence:
        close_sound(out, tr)
        return
    if args.serial:
        rows, what = serial_rows(args.serial, settings.num_zones), "serial " + args.serial
    elif args.mpr121:
        from mpr121 import mpr121_rows
        rows = mpr121_rows(settings.num_zones, args.i2c_bus, args.i2c_address)
        what = f"mpr121 i2c-{args.i2c_bus} 0x{args.i2c_address:02x} (keep hands away for 1 s)"
    else:
        rows, what = sim_rows(args.sim, settings, loop=not args.once), "sim " + args.sim
    print(f"bridge: {what}"
          f" -> osc {host}:{port}", file=sys.stderr)
    print("bridge: interactions " + ", ".join(f"{k} {v:g}" for k, v in amounts.items()), file=sys.stderr)
    print(f"bridge: composition {plan['composition']}", file=sys.stderr)
    last_print = 0.0
    t_start = None
    # systemd stops us with SIGTERM: leave through the finally below.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    dog = Watchdog()
    dog.notify("READY=1")
    try:
        for now, row in rows:
            dog.alive(now)
            t_start = now if t_start is None else t_start
            if keeper.keep(now):
                t_start = now  # sounds (re)loaded: send the slot gains and interactions again
            params = tr.update(row, now)
            # Interactions, gains and pans go out with the first full sends (3 s), then
            # again only after a reload.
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
    except KeyboardInterrupt:
        pass
    finally:
        # The patch holds the last values: without this, stopping while a hand or a
        # tail is there would leave the sound on for good.
        close_sound(out, tr)


if __name__ == "__main__":
    main()
