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

    def direction(self, signal: str, set_to: str | None = None) -> str:
        if set_to is not None:
            if set_to not in ("up", "down"):
                raise ValueError("direction must be 'up' or 'down'")
            self._dir[signal] = set_to
        if signal in self._dir:
            return self._dir[signal]
        # recover a persisted direction from the store (last one wins), else the default
        if self.store.exists():
            d = None
            for line in self.store.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    e = json.loads(line)
                    if e["signal"] == signal and e.get("direction"):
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
        d = direction or self._dir.get(signal) or DEFAULT_DIRECTION.get(signal, "up")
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
        if not self.store.exists():
            return False
        for line in self.store.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                e = json.loads(line)
                if e.get("signal") == signal and e.get("dir_explicit"):
                    return True
        return False

    def _series(self, signal: str) -> list[float]:
        if not self.store.exists():
            return []
        out = []
        for line in self.store.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            if e["signal"] == signal:
                out.append(float(e["value"]))
        return out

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
        sd = math.sqrt(sum((x - bm) ** 2 for x in base) / (n_base - 1)) if n_base > 1 else 0.0
        rm = sum(recent) / n_rec
        delta = rm - bm
        degrade = delta if d == "up" else -delta           # positive = worse
        b4, r4, d4 = round(bm, 4), round(rm, 4), round(delta, 4)
        # Degenerate baseline (≈0 variance): identical readings carry NO information about the
        # metric's natural spread, so a non-trivial move CANNOT be standardized. Honest answer is
        # "unknown" — never a false-RED (any move looks infinitely significant) and never a silent
        # OK that masks a real low-variance drift. A genuinely tight-but-nonzero process (real sd)
        # is NOT degenerate and gets a real z below, so a small sustained drop there still fires.
        if sd <= 1e-12:
            # Degenerate baseline: no variance to standardize against. Still be useful AND honest —
            # a move in the GOOD direction (or none) is ok; a move LARGE relative to a pinned level
            # is very likely real drift; a SMALL move is genuinely ambiguous (unknown); and a level
            # of ~0 has no scale at all, so nothing can be judged.
            if degrade <= 1e-12:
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
        z = degrade / (sd / math.sqrt(n_rec))
        if not math.isfinite(z):
            return _out("unknown", "non-finite statistic", bm=b4, rm=r4, delta=d4)
        level = "red" if z >= self.red_z else ("amber" if z >= self.amber_z else "ok")
        return _out(level, "", bm=b4, rm=r4, delta=d4, z=round(z, 2), confident=True)

    def signals(self) -> list[str]:
        if not self.store.exists():
            return []
        seen: list[str] = []
        for line in self.store.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                sg = json.loads(line)["signal"]
                if sg not in seen:
                    seen.append(sg)
        return seen

    def beacons(self) -> list[dict]:
        return [self.assess(s) for s in self.signals()]

    def worst_level(self) -> str:
        order = {"red": 3, "amber": 2, "ok": 1, "unknown": 0}
        levels = [b["level"] for b in self.beacons()]
        return max(levels, key=lambda lvl: order[lvl]) if levels else "unknown"


__all__ = ["DriftWatch", "DEFAULT_DIRECTION"]
