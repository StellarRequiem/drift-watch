# G4 — adversarial "Prove-It" pass (drift-watch)

An independent, fresh-context adversary attacked the tool (after the flat-baseline noise-floor fix
from the prior round) and reproduced six breaks. The two HIGH ones *inverted the tool's purpose* —
it reported calm exactly when the stream was broken or genuinely eroding. All real ones fixed.

## Fixed
- **HIGH — NaN/inf masked as OK.** A non-finite `z` fell through both threshold comparisons to
  `ok` with `confident=True`; a divide-by-zero/missing value upstream → "all clear", exit 0.
  Fixed: **reject non-finite values at `record()`** (broken data isn't a signal), plus a
  defensive `isfinite(z)` → `unknown` in `assess()`.
- **HIGH — the relative noise floor masked real low-variance drift.** `min_rel_sd` cured the
  flat-baseline false-RED but turned a genuine small *sustained* drop on a tight process
  (0.800±0.0005 → 0.788, ~70σ) into "OK" — the exact silent-erosion case the tool exists for.
  Fixed: **removed the relative floor**; use the true sd. A degenerate (sd≈0) baseline is handled
  explicitly (below); a genuinely tight-but-nonzero process now fires correctly.
- **MED — zero-centered metric false-RED.** `max(|bm|,|rm|,1e-9)` collapsed the floor for a
  metric centered on 0, so a trivial move read as ∞-significant. Fixed by the degenerate path: a
  ~zero level has no scale → `unknown`, never a false-RED.
- **MED — custom signal silently defaulted to direction "up".** A "down=worse" metric collapsing
  read as improvement. Fixed: track whether direction was declared; `assess()` returns
  `direction_assumed`, and the CLI flags it.

## The degenerate-baseline design (the crux)
A zero-variance baseline can't be standardized. Rather than silently floor (masks real drift) or
blanket-`unknown` (misses an obvious 4× jump on a pinned metric), the honest rule:
worsening move in the good direction / none → `ok`; ≥ `degenerate_rel` (10%, tunable) of a pinned
level → `red` *by relative magnitude, stated in the reason as not-a-z-test*; smaller → `unknown`;
~zero level (no scale) → `unknown`. Useful on discretized metrics, honest about what it can't judge.

## Documented, not silently changed (honest scope)
- The statistic is a mean-based z-test: outlier-sensitive in a short recent window, and
  significance scales with `recent_n`. It's a tripwire to prompt a look, paired with the raw delta
  — not a robust estimator. Stated in the README.

## What held
Baseline/recent split (no overlap/off-by-one); sample (n−1) std, guarded; direction sign for known
signals; thin-recent can't emit a confident verdict; `worst_level` has no KeyError; improvement
never alarms; direction persists across instances.

**Verification:** `pytest -q` → 14 passed (9 original + 5 G4 regressions).

## Round 2 — second independent adversarial pass (fixes verified)
- **HIGH — `(x-bm)**2` raised `OverflowError` on huge finite values**, before any isfinite check,
  crashing the whole `report`. Fixed: the sum-of-squares + z is wrapped → `unknown` on overflow.
- **HIGH — direction silently flipped to "up" in a fresh process.** `record()` resolved direction
  from in-process state only, so a declared "down=worse" signal recorded without `--direction` in a
  new CLI run wrote "up" and read backwards (with false confidence). Fixed: `record()` resolves
  through `direction()`, which recovers the persisted direction.
- **HIGH/MED — the absolute `1e-12` degeneracy cutoff ate a real tiny sd**, masking genuine
  low-variance drift. Fixed: degeneracy is now an **equality test** (`max(base)==min(base)` — all
  readings identical) — a tiny-but-real sd is no longer mistaken for degenerate.
- **MED — a torn store line crashed every read path** (`json.loads` unguarded). Fixed: a tolerant
  `_records()` reader (stop at a torn line) backs `_series`/`signals`/`direction`/`_direction_known`.
- HELD: Regime-A overflow (mean→inf) already caught; window split; √n scaling (documented);
  direction within a single process; improvement-never-alarms; degenerate large-move RED.
- Noted (documented tradeoff): with the noise floor gone, a single outlier in a short recent window
  can red-alarm a tight process — the README states the statistic is a mean-based tripwire, not robust.
