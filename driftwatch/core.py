"""driftwatch — early-warning for silent work-quality erosion as a workforce leans on AI.

The transition pain (G0-verified, 2026): skill atrophy, automation bias, "AI slop," the
"verification bottleneck" — an org's output quality degrades *gradually and invisibly* as
people shift from doing to rubber-stamping, until a public failure. The problem is loudly
documented; what's missing is a tool that watches the WORK SYSTEM's quality (not the model's)
and beacons the drift before the wall.

driftwatch records quality signals over time, holds a baseline, and classifies each signal
green / amber / red by how far the recent window has degraded from that baseline — direction-
aware (some signals up=worse, some down=worse) and HONEST: it returns ``unknown`` ("not enough
baseline yet") rather than alarm on noise. The Lighthouse-beacon discipline at org scale;
loop-canary's catch-rate is a natural input signal, so the oversight tools compose.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

# direction = which way is WORSE.
#   "up"   : higher is worse  (rework_rate, defect_rate, override_rate, time_to_correct, ai_slop_rate)
#   "down" : lower is worse   (catch_rate, first_pass_yield, review_depth)
DEFAULT_DIRECTION = {
    "rework_rate": "up", "defect_rate": "up", "override_rate": "up", "time_to_correct": "up",
    "ai_slop_rate": "up", "escaped_defects": "up", "incident_rate": "up",
    "catch_rate": "down", "first_pass_yield": "down", "review_depth": "down",
}


class DriftWatch:
    """Records quality signals and assesses drift. ``assess`` compares the most recent
    ``recent_n`` points against the preceding ``baseline_n`` and flags degradation in the bad
    direction by a z-score on the recent mean. Reproducible (a defined statistic, not a black
    box) and honest (``unknown`` until ``min_baseline`` points exist)."""

    def __init__(self, store: str | Path, *, baseline_n: int = 20, recent_n: int = 8,
                 amber_z: float = 1.5, red_z: float = 3.0, min_baseline: int = 8,
                 degenerate_rel: float = 0.10):
        self.store = Path(store)
        self.baseline_n = baseline_n
        self.recent_n = recent_n
        self.amber_z = amber_z
        self.red_z = red_z
        self.min_baseline = min_baseline
        # On a zero-variance baseline a z-test is undefined; a worsening move ≥ this fraction of
        # the (pinned) level is flagged by relative magnitude instead. Tunable + explained, not hidden.
        self.degenerate_rel = degenerate_rel
        self._dir = dict(DEFAULT_DIRECTION)

    def _records(self):
        """Parsed store records, tolerant of a torn trailing line (stop, don't crash every read)."""
        if not self.store.exists():
            return
        for line in self.store.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                break

    def direction(self, signal: str, set_to: str | None = None) -> str:
        if set_to is not None:
            if set_to not in ("up", "down"):
                raise ValueError("direction must be 'up' or 'down'")
            self._dir[signal] = set_to
        if signal in self._dir:
            return self._dir[signal]
        # recover a persisted direction from the store (last one wins), else the default
        d = None
        for e in self._records():
            if e.get("signal") == signal and e.get("direction"):
                d = e["direction"]
        if d:
            self._dir[signal] = d
            return d
        return DEFAULT_DIRECTION.get(signal, "up")

    def record(self, signal: str, value: float, *, ts=None, direction: str | None = None) -> dict:
        if direction is not None and direction not in ("up", "down"):
            raise ValueError("direction must be 'up' or 'down'")
        v = float(value)
        if not math.isfinite(v):
            raise ValueError(f"value must be finite, got {value!r}")  # NaN/inf is broken data, not a signal
        # Resolve through direction() so a fresh process RECOVERS the persisted direction instead of
        # silently writing "up" — otherwise a declared "down=worse" signal flips and reads backwards.
        d = direction or self.direction(signal)
        self._dir[signal] = d
        # mark whether the direction is KNOWN (declared, or a built-in signal) vs assumed — so a
        # custom signal silently defaulting to "up" can be surfaced rather than read as fact.
        explicit = direction is not None or signal in DEFAULT_DIRECTION
        ev = {"signal": str(signal), "value": v, "ts": ts, "direction": d, "dir_explicit": explicit}
        with self.store.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, sort_keys=True, separators=(",", ":")) + "\n")
        return ev

    def _direction_known(self, signal: str) -> bool:
        """True iff this signal's direction was declared explicitly or is a built-in default."""
        if signal in DEFAULT_DIRECTION:
            return True
        return any(e.get("signal") == signal and e.get("dir_explicit") for e in self._records())

    def _series(self, signal: str) -> list[float]:
        return [float(e["value"]) for e in self._records() if e.get("signal") == signal]

    def assess(self, signal: str) -> dict:
        s = self._series(signal)
        d = self.direction(signal)
        assumed = not self._direction_known(signal)
        recent = s[-self.recent_n:]
        base = s[:-self.recent_n][-self.baseline_n:] if len(s) > self.recent_n else []
        n_base, n_rec = len(base), len(recent)

        def _out(level, reason, *, bm=None, rm=None, delta=None, z=None, confident=False):
            return {"signal": signal, "level": level, "direction": d, "direction_assumed": assumed,
                    "baseline_mean": bm, "recent_mean": rm, "delta": delta, "z": z,
                    "n_baseline": n_base, "n_recent": n_rec, "confident": confident, "reason": reason}

        if n_base < self.min_baseline or n_rec == 0:
            return _out("unknown", "not enough baseline yet")
        bm = sum(base) / n_base
        rm = sum(recent) / n_rec
        delta = rm - bm
        degrade = delta if d == "up" else -delta           # positive = worse
        b4, r4, d4 = round(bm, 4), round(rm, 4), round(delta, 4)
        # Degenerate baseline = all readings IDENTICAL — tested by equality, NOT an sd threshold, so a
        # genuinely tiny-but-real sd is not mistaken for degenerate and masked. Identical readings
        # carry no variance info, so a move can't be standardized. Be useful AND honest: a move in the
        # good direction (or none) is ok; a move large relative to a pinned level is likely real drift
        # (flagged by relative magnitude); a small move is ambiguous (unknown); a ~zero level has no
        # scale at all.
        if max(base) == min(base):
            noise = 1e-12 * max(abs(bm), abs(rm))   # scale-relative float-rounding tolerance for "no move"
            if degrade <= noise:                     # improved, flat, or within float noise → ok
                return _out("ok", "", bm=b4, rm=r4, delta=d4, z=0.0, confident=True)
            if abs(bm) <= 1e-9:
                return _out("unknown", "degenerate baseline at ~zero level — no scale to judge Δ",
                            bm=b4, rm=r4, delta=d4)
            rel = abs(delta) / abs(bm)
            if rel >= self.degenerate_rel:
                return _out("red", f"degenerate baseline (sd≈0): Δ is {rel:.0%} of a pinned level — "
                            "flagged by relative magnitude, not a z-test", bm=b4, rm=r4, delta=d4,
                            confident=True)
            return _out("unknown", f"degenerate baseline; Δ is only {rel:.0%} of level — too small to "
                        "distinguish from noise without spread", bm=b4, rm=r4, delta=d4)
        # Real (nonzero) variance. Guard the sum-of-squares against OverflowError on huge finite
        # values (x**2 raises rather than returning inf, before any isfinite check can run).
        try:
            sd = math.sqrt(sum((x - bm) ** 2 for x in base) / (n_base - 1))
            z = degrade / (sd / math.sqrt(n_rec))
        except OverflowError:
            return _out("unknown", "non-finite statistic (overflow on a huge value)", bm=b4, rm=r4, delta=d4)
        if not math.isfinite(z):
            return _out("unknown", "non-finite statistic", bm=b4, rm=r4, delta=d4)
        level = "red" if z >= self.red_z else ("amber" if z >= self.amber_z else "ok")
        return _out(level, "", bm=b4, rm=r4, delta=d4, z=round(z, 2), confident=True)

    def signals(self) -> list[str]:
        seen: list[str] = []
        for e in self._records():
            sg = e.get("signal")
            if sg and sg not in seen:
                seen.append(sg)
        return seen

    def beacons(self) -> list[dict]:
        return [self.assess(s) for s in self.signals()]

    def worst_level(self) -> str:
        order = {"red": 3, "amber": 2, "ok": 1, "unknown": 0}
        levels = [b["level"] for b in self.beacons()]
        return max(levels, key=lambda lvl: order[lvl]) if levels else "unknown"


__all__ = ["DriftWatch", "DEFAULT_DIRECTION"]
