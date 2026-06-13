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
                 min_rel_sd: float = 0.02):
        self.store = Path(store)
        self.baseline_n = baseline_n
        self.recent_n = recent_n
        self.amber_z = amber_z
        self.red_z = red_z
        self.min_baseline = min_baseline
        self.min_rel_sd = min_rel_sd     # noise floor: a flat baseline can't make tiny moves significant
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
        d = direction or self._dir.get(signal) or DEFAULT_DIRECTION.get(signal, "up")
        self._dir[signal] = d
        ev = {"signal": str(signal), "value": float(value), "ts": ts, "direction": d}
        with self.store.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, sort_keys=True, separators=(",", ":")) + "\n")
        return ev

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
        recent = s[-self.recent_n:]
        base = s[:-self.recent_n][-self.baseline_n:] if len(s) > self.recent_n else []
        n_base, n_rec = len(base), len(recent)
        if n_base < self.min_baseline or n_rec == 0:
            return {"signal": signal, "level": "unknown", "reason": "not enough baseline yet",
                    "direction": d, "baseline_mean": None, "recent_mean": None, "delta": None,
                    "z": None, "n_baseline": n_base, "n_recent": n_rec, "confident": False}
        bm = sum(base) / n_base
        sd = math.sqrt(sum((x - bm) ** 2 for x in base) / (n_base - 1)) if n_base > 1 else 0.0
        rm = sum(recent) / n_rec
        delta = rm - bm
        degrade = delta if d == "up" else -delta           # positive = worse
        # Noise floor: a flat baseline (sd≈0) must not make a tiny move infinitely significant.
        # Anything smaller than ~min_rel_sd of the signal's magnitude is treated as noise.
        noise = max(sd, self.min_rel_sd * max(abs(bm), abs(rm), 1e-9))
        z = degrade / (noise / math.sqrt(n_rec))
        level = "red" if z >= self.red_z else ("amber" if z >= self.amber_z else "ok")
        return {"signal": signal, "level": level, "direction": d,
                "baseline_mean": round(bm, 4), "recent_mean": round(rm, 4), "delta": round(delta, 4),
                "z": round(z, 2), "n_baseline": n_base, "n_recent": n_rec, "confident": True, "reason": ""}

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
