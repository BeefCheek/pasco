# pasco v2 — loops played by proximity trajectories

The multirémine gives 12 proximity values (no piezo). `bridge/` turns them into
trajectories per patte (presence, approach, position, sweep, still, spread,
tail, lead), interactions between the two pattes (distance, mirror, handover),
and sends them as RNBO parameters over OSC.

- `settings.json` — everything chosen at installation: the zones of each patte,
  the composition (`cristal`, `souffle`, `insecte`, `pasco1`), the interactions
  (`base` = none, `complet` = all four, or amounts 0..1), the OSC targets.
- `bridge/bridge.py` — `--serial /dev/ttyACM0 --pi` on the Pi, `--sim tour` to try without the board.
- `tools/loops.py` — makes every sound loop without a cut (crossfade at the seam),
  writes `sounds/loops/<composition>/` for the patch.
- `tools/render_examples.py` — offline prototype of the patch (granular loops,
  filter, echo, reverb), renders examples and spectrograms.
- `max/make_buftest.py` — the RNBO test that showed sounds can be swapped on the
  Pi at runtime (`/rnbo/inst/0/data_refs/<buffer> <file>`), no re-export.

Sounds are not in the repository (third-party, the repo is public): put the
PROP SON PASCO files in `sounds/prop/` or point `sounds_dir` at them.

Tests: `python3 -m unittest discover -s rnbo_v2/tests` from the repo root.
The sculpture is silent when nobody is near: every layer is gated by presence.
