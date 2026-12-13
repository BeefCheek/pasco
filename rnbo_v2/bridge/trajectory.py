"""
trajectory.py — read proximity trajectories from the multirémine's 12 zones.

The board gives one value per zone: how close a hand is (no contact sound,
no piezo). So a gesture is a trajectory, not a touch type. For each group of
zones (a "patte" of the sculpture) this module tracks:

    presence   0..1   how close the hand is (loudest zone of the group)
    approach  -1..1   coming closer (+) or going away (-)
    position   0..1   where along the group's zones the hand is
    sweep      0..1   how fast that position travels (a hand sliding along)
    still      0..1   grows while the hand hovers without moving
    spread     0..1   one finger (0) .. flat hand over every zone (1)
    tail       0..1   1 when the hand leaves, then decays: the trace it leaves
    lead       0/1    the group that was touched first keeps the lead
    state      0..5   off, approach, hover, sweep, hold, leave (for display
                      and for switching behaviours in the patch)

and globally:

    together   0..1   several groups at once (two hands)
    idle       0..1   time since anybody came, 1 after idle_full_s

between the first two groups (the two pattes):

    distance   0..1   how far apart the two hands are along their pattes
                      (same zone index = 0); held when a hand is missing
    mirror     0..1   grows while both hands hover over the same zone
    handover   0..1   1 when a hand leaves one patte and lands on the other
                      within handover_window_s, then decays over handover_s
    handover_to 0..2  which group it landed on (1 or 2; 0 = none yet)

The centre zone(s), between the two pattes, belong to neither ("centre" in the
settings, may be empty). A hand there wakes both pattes at once and opens the
accent: it is merged into what the groups send (presence, approach, still,
tail) and into together, so the patch needs nothing new. The pair gestures
(distance, mirror, handover) and the lead only follow hands on the pattes.

Pure Python, no I/O: the bridge feeds it frames, the tests feed it fakes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math

STATES = ("off", "approach", "hover", "sweep", "hold", "leave")


@dataclass
class Settings:
    num_zones: int = 12
    groups: list[list[int]] = field(
        default_factory=lambda: [[0, 1, 2, 3, 4, 5], [6, 7, 8, 9, 10, 11]]
    )
    centre: list[int] = field(default_factory=list)  # between the pattes, in neither
    centre_level: float = 0.85       # how strongly the centre wakes each patte
    centre_together: float = 1.0     # how much of the two-hand accent it opens (1 = as two hands)
    ignored_zones: list[int] = field(default_factory=list)
    cap: list[float] = field(default_factory=lambda: [250.0] * 12)
    deadband: list[float] = field(default_factory=lambda: [6.0] * 12)

    zone_smooth_s: float = 0.04      # per-zone smoothing time constant
    presence_on: float = 0.15        # a group becomes active above this
    presence_off: float = 0.08       # ...and inactive below this
    # What the patch hears. None: nothing below presence_on (a threshold). A number:
    # no threshold, presence ** curve, so a light touch plays softly (curve 2:
    # half the signal gives 25 %); under curve_floor (-54 dB) it is 0: silent at rest.
    curve: float | None = None
    curve_floor: float = 0.002
    approach_smooth_s: float = 0.12
    approach_full: float = 1.0       # presence units per second that read as 1
    position_power: float = 2.0      # sharpens the centroid toward the closest zone
    sweep_smooth_s: float = 0.15
    sweep_full: float = 1.5          # position units per second that read as 1
    still_band: float = 0.12         # |approach| and sweep under this = not moving
    still_rise_s: float = 1.5        # time to reach still = 1
    still_fall_s: float = 0.25
    tail_s: float = 4.0              # how long the trace of a leaving hand lasts
    lead_release_s: float = 0.6      # the lead survives a short absence
    together_smooth_s: float = 0.3
    idle_full_s: float = 20.0
    distance_smooth_s: float = 0.2
    mirror_band: float = 0.15        # distance under this = same zone
    mirror_rise_s: float = 0.8
    mirror_fall_s: float = 0.3
    handover_window_s: float = 0.8   # leave one patte, land on the other within this
    handover_s: float = 2.5          # how long the handover gesture lasts

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        s = cls(**known)
        n = s.num_zones
        for name in ("cap", "deadband"):
            values = getattr(s, name)
            if len(values) != n:
                raise ValueError(f"{name} has {len(values)} values, expected {n}")
        for g in s.groups:
            for z in g:
                if not 0 <= z < n:
                    raise ValueError(f"group zone {z} outside 0..{n - 1}")
        in_groups = {z for g in s.groups for z in g}
        for z in s.centre:
            if not 0 <= z < n:
                raise ValueError(f"centre zone {z} outside 0..{n - 1}")
            if z in in_groups:
                raise ValueError(f"zone {z} is both in the centre and in a group")
        return s


def _ema(prev: float, target: float, dt: float, tau: float) -> float:
    if tau <= 0:
        return target
    a = 1.0 - math.exp(-dt / tau)
    return prev + a * (target - prev)


def _clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


@dataclass
class GroupState:
    presence: float = 0.0
    approach: float = 0.0
    position: float = 0.5
    sweep: float = 0.0
    still: float = 0.0
    spread: float = 0.0
    tail: float = 0.0
    lead: int = 0
    state: int = 0
    active: bool = False
    last_active_t: float = -1e9


class Trajectory:
    def __init__(self, settings: Settings | None = None):
        self.s = settings or Settings()
        self.zones = [0.0] * self.s.num_zones
        self.groups = [GroupState() for _ in self.s.groups]
        self.centre = GroupState()
        self.together = 0.0
        self.idle = 1.0
        self._last_any_t = None
        self._leader: int | None = None
        self._t = None
        self.distance = 0.0
        self.mirror = 0.0
        self.handover = 0.0
        self.handover_to = 0

    # -- zone values -------------------------------------------------------
    def normalize(self, raw: list[float]) -> list[float]:
        s = self.s
        out = []
        for i in range(s.num_zones):
            if i in s.ignored_zones or i >= len(raw):
                out.append(0.0)
                continue
            v = (raw[i] - s.deadband[i]) / max(s.cap[i], 1e-6)
            out.append(_clamp(v, 0.0, 1.0))
        return out

    # -- one frame -----------------------------------------------------------
    def update(self, raw: list[float], t: float) -> dict[str, float]:
        """Feed one frame of raw zone values at time t (seconds)."""
        s = self.s
        dt = 0.0 if self._t is None else max(t - self._t, 0.0)
        self._t = t
        if self._last_any_t is None:
            self._last_any_t = t - s.idle_full_s  # start idle

        norm = self.normalize(raw)
        for i, v in enumerate(norm):
            self.zones[i] = _ema(self.zones[i], v, dt, s.zone_smooth_s) if dt else v

        was_active = [g.active for g in self.groups]
        for gi, zones in enumerate(s.groups):
            self._update_group(self.groups[gi], zones, dt, t)
        if len(self.groups) >= 2:
            self._update_pair(was_active, dt, t)
        if s.centre:
            self._update_group(self.centre, s.centre, dt, t)

        self._update_lead(t)

        n_active = sum(1 for g in self.groups if g.active)
        if n_active or self.centre.active:
            self._last_any_t = t
        target = 1.0 if n_active >= 2 else s.centre_together if self.centre.active else 0.0
        self.together = _ema(self.together, target, dt, s.together_smooth_s) if dt else target
        self.idle = _clamp((t - self._last_any_t) / s.idle_full_s, 0.0, 1.0)
        return self.params()

    def _update_group(self, g: GroupState, zones: list[int], dt: float, t: float):
        s = self.s
        vals = [self.zones[z] for z in zones]
        presence = max(vals) if vals else 0.0

        # Approach: smoothed derivative of presence.
        if dt > 0:
            raw_rate = (presence - g.presence) / dt / s.approach_full
            g.approach = _ema(g.approach, _clamp(raw_rate, -1.0, 1.0), dt, s.approach_smooth_s)

        # Active with hysteresis.
        was_active = g.active
        if g.active and presence < s.presence_off:
            g.active = False
        elif not g.active and presence > s.presence_on:
            g.active = True
        if g.active:
            g.last_active_t = t

        # Position (only meaningful while a hand is there: hold it otherwise).
        new_pos = g.position
        if presence > s.presence_off and len(zones) > 1:
            w = [v ** s.position_power for v in vals]
            tot = sum(w)
            if tot > 1e-9:
                new_pos = sum(i * wi for i, wi in enumerate(w)) / tot / (len(zones) - 1)
        if dt > 0 and g.active and was_active:
            rate = abs(new_pos - g.position) / dt / s.sweep_full
            g.sweep = _ema(g.sweep, _clamp(rate, 0.0, 1.0), dt, s.sweep_smooth_s)
        elif dt > 0:
            g.sweep = _ema(g.sweep, 0.0, dt, s.sweep_smooth_s)
        g.position = new_pos

        # Spread: flat hand over many zones (1) vs one zone (0).
        if presence > s.presence_off and len(zones) > 1:
            ratio = sum(vals) / presence  # 1 .. len(zones)
            g.spread = _clamp((ratio - 1.0) / (len(zones) - 1), 0.0, 1.0)
        elif dt > 0:
            g.spread = _ema(g.spread, 0.0, dt, 0.3)

        # Stillness: hovering without moving.
        moving = abs(g.approach) > s.still_band or g.sweep > s.still_band
        if dt > 0:
            if g.active and not moving:
                g.still = _clamp(g.still + dt / s.still_rise_s, 0.0, 1.0)
            else:
                g.still = _clamp(g.still - dt / s.still_fall_s, 0.0, 1.0)

        # Tail: the trace of a hand that leaves.
        if was_active and not g.active:
            g.tail = 1.0
        elif g.active:
            g.tail = 0.0
        elif dt > 0:
            g.tail = max(0.0, g.tail - dt / s.tail_s)

        g.presence = presence
        g.state = self._state(g)

    def _update_pair(self, was_active: list[bool], dt: float, t: float):
        """Interactions between the two pattes."""
        s = self.s
        a, b = self.groups[0], self.groups[1]
        both = a.active and b.active
        if both:
            d = abs(a.position - b.position)
            self.distance = _ema(self.distance, d, dt, s.distance_smooth_s) if dt else d
        # Mirror: both hands over the same zone, without moving much.
        if dt > 0:
            if both and self.distance < s.mirror_band:
                self.mirror = _clamp(self.mirror + dt / s.mirror_rise_s, 0.0, 1.0)
            else:
                self.mirror = _clamp(self.mirror - dt / s.mirror_fall_s, 0.0, 1.0)
        # Handover: a group lands while the other one left less than a window ago.
        for i, (g, other) in enumerate(((a, b), (b, a))):
            landed = g.active and not was_active[i]
            left_recently = (not other.active) and other.tail > 0 and \
                (t - other.last_active_t) <= s.handover_window_s
            if landed and left_recently:
                self.handover = 1.0
                self.handover_to = i + 1
        if dt > 0 and self.handover > 0:
            self.handover = max(0.0, self.handover - dt / s.handover_s)

    def _state(self, g: GroupState) -> int:
        if not g.active:
            return STATES.index("leave") if g.tail > 0.05 else STATES.index("off")
        if g.still > 0.6:
            return STATES.index("hold")
        if g.sweep > 0.3:
            return STATES.index("sweep")
        if g.approach > 0.25:
            return STATES.index("approach")
        return STATES.index("hover")

    def _update_lead(self, t: float):
        s = self.s
        if self._leader is not None:
            g = self.groups[self._leader]
            if not g.active and t - g.last_active_t > s.lead_release_s:
                self._leader = None
        if self._leader is None:
            # The group that has been active the longest... or simply any active
            # one, in order: the first to cross presence_on wins on that frame.
            candidates = [i for i, g in enumerate(self.groups) if g.active]
            if candidates:
                self._leader = max(candidates, key=lambda i: self.groups[i].presence)
        for i, g in enumerate(self.groups):
            g.lead = 1 if i == self._leader else 0

    # -- output --------------------------------------------------------------
    def _heard(self, g: GroupState) -> float:
        """The presence the patch gets: exactly 0 until a hand is really there
        (presence_on), since anything above 0 opens the sound; then it fades to 0
        as the hand reaches presence_off."""
        if self.s.curve:
            v = g.presence ** self.s.curve
            return v if v >= self.s.curve_floor else 0.0
        if not g.active:
            return 0.0
        off = self.s.presence_off
        return _clamp((g.presence - off) / (1.0 - off), 0.0, 1.0)

    def params(self) -> dict[str, float]:
        out: dict[str, float] = {}
        c = self.centre
        c_pres = self._heard(c) * self.s.centre_level
        for i, g in enumerate(self.groups, start=1):
            p = f"g{i}_"
            own = self._heard(g)
            by_centre = c_pres > own  # the centre hand is the closest one here
            out[p + "presence"] = round(max(own, c_pres), 4)
            out[p + "approach"] = round(c.approach if by_centre else g.approach, 4)
            out[p + "position"] = round(g.position, 4)
            out[p + "sweep"] = round(g.sweep, 4)
            out[p + "still"] = round(c.still if by_centre else g.still, 4)
            out[p + "spread"] = round(g.spread, 4)
            # A patte with a hand on it has no trace; otherwise the longest one wins.
            out[p + "tail"] = round(0.0 if g.active else max(g.tail, c.tail), 4)
            out[p + "lead"] = float(g.lead)
            out[p + "state"] = float(g.state)
        out["together"] = round(self.together, 4)
        out["idle"] = round(self.idle, 4)
        if len(self.groups) >= 2:
            # Held from the last pair of hands; a centre hand alone must not inherit it.
            alone = c.active and not all(g.active for g in self.groups[:2])
            out["distance"] = 0.0 if alone else round(self.distance, 4)
            out["mirror"] = round(self.mirror, 4)
            out["handover"] = round(self.handover, 4)
            out["handover_to"] = float(self.handover_to)
        return out
