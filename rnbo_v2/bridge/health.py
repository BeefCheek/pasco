"""
health.py — keeps pasco v2 running on the Pi without anyone around.

    python3 health.py              # every 30 s, as the pasco-v2-health service

Ported from the sculptures_zoe health checker and Wi-Fi manager:
  - RNBO: if the runner stops answering on OSCQuery (or has no instance), restart
    rnbooscquery, at most 3 times in a row, 60 s apart; the count resets once it
    answers again.
  - Wi-Fi: if the router is unreachable for two checks, reconnect with nmcli, so
    SSH over Tailscale comes back by itself.
  - Log: every 5 min one line with CPU temperature, load, memory, disk, Tailscale,
    RNBO and bridge state, in ~/pasco_v2/logs/health.log (rotated, 5 x 1 MB).

The bridge itself is restarted by systemd (Restart=always), the silence when
nobody is near is done by the patch (gate), so neither is here.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import shutil
import subprocess
import time
import urllib.request

QUERY = "http://127.0.0.1:5678/rnbo/inst"
LOG_DIR = os.path.expanduser("~/pasco_v2/logs")
CHECK_S = 30
STATS_S = 300
RNBO_MAX_RESTARTS = 3
RNBO_COOLDOWN_S = 60

log = logging.getLogger("pasco-v2-health")


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    fh = logging.handlers.RotatingFileHandler(os.path.join(LOG_DIR, "health.log"),
                                              maxBytes=1_000_000, backupCount=5)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.addHandler(fh)
    log.addHandler(sh)
    log.setLevel(logging.INFO)


def sh(*cmd: str, timeout: float = 10) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def rnbo_ok() -> bool:
    """The runner answers and has at least one instance loaded."""
    try:
        with urllib.request.urlopen(QUERY, timeout=3) as r:
            contents = json.load(r).get("CONTENTS", {})
    except (OSError, ValueError):
        return False
    return any(k.isdigit() for k in contents)


def wifi_ok() -> bool:
    code, gw = sh("sh", "-c", "ip route | awk '/default/ {print $3; exit}'")
    if not gw:
        return False
    return sh("ping", "-c", "1", "-W", "2", gw)[0] == 0


def stats() -> str:
    parts = []
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as f:
            parts.append(f"temp {int(f.read()) / 1000:.1f}C")
    except OSError:
        pass
    parts.append("load %.2f %.2f %.2f" % os.getloadavg())
    try:
        with open("/proc/meminfo") as f:
            m = {l.split(":")[0]: int(l.split()[1]) for l in f}
        parts.append(f"mem {100 * (1 - m['MemAvailable'] / m['MemTotal']):.0f}%")
    except (OSError, KeyError, ValueError):
        pass
    du = shutil.disk_usage("/")
    parts.append(f"disk {100 * du.used / du.total:.0f}%")
    code, ip = sh("tailscale", "ip", "-4")
    parts.append(f"tailscale {ip if code == 0 and ip else 'down'}")
    parts.append(f"rnbo {'ok' if rnbo_ok() else 'DOWN'}")
    parts.append(f"bridge {sh('systemctl', 'is-active', 'pasco-v2-bridge')[1]}")
    return " | ".join(parts)


def main():
    setup_logging()
    log.info("start: %s", stats())
    restarts, last_restart, wifi_bad, next_stats = 0, 0.0, 0, time.monotonic() + STATS_S
    time.sleep(CHECK_S)  # let the runner load its patch after boot
    while True:
        now = time.monotonic()
        if rnbo_ok():
            if restarts:
                log.info("rnbo answers again")
            restarts = 0
        elif restarts < RNBO_MAX_RESTARTS and now - last_restart > RNBO_COOLDOWN_S:
            restarts += 1
            last_restart = now
            log.warning("rnbo not answering: restart %d/%d", restarts, RNBO_MAX_RESTARTS)
            code, out = sh("sudo", "-n", "systemctl", "restart", "rnbooscquery", timeout=60)
            if code:
                log.error("restart failed: %s", out)
        elif restarts >= RNBO_MAX_RESTARTS and now - last_restart > 600:
            restarts = 0  # try again every 10 min rather than give up for good

        if wifi_ok():
            wifi_bad = 0
        else:
            wifi_bad += 1
            if wifi_bad >= 2:
                log.warning("wifi down: reconnecting")
                code, conn = sh("sh", "-c", "nmcli -t -f NAME,TYPE connection show | "
                                            "awk -F: '$2 ~ /wireless/ {print $1; exit}'")
                if conn:
                    sh("sudo", "-n", "nmcli", "connection", "up", conn, timeout=40)
                wifi_bad = 0

        if now >= next_stats:
            log.info(stats())
            next_stats = now + STATS_S
        time.sleep(CHECK_S)


if __name__ == "__main__":
    main()
