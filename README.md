# drift-watch — is your quality quietly eroding as you lean on the model?

> As a workforce adopts LLM-augmented work, output quality can degrade **gradually and
> invisibly** — skill atrophy, automation bias, "AI slop," the verification bottleneck — until a
> public failure. The problem is loudly documented in 2026; what's missing is a tool that watches
> the *work system's* quality (not the model's) and warns you **before** the wall.

`drift-watch` records quality signals over time, holds a baseline, and beacons each signal
**green / amber / red** by how far the recent window has degraded — **direction-aware** (some
signals up=worse, some down=worse) and **honest**: it returns `unknown` ("not enough baseline
yet") rather than alarming on noise.

```sh
pip install -e .

drift-watch record --signal rework_rate --value 0.12     # up = worse
drift-watch record --signal catch_rate  --value 0.61     # down = worse (from loop-canary)
drift-watch record --signal override_rate --value 0.08
# ...one observation per cycle...

drift-watch report
#   drift-watch — work-quality beacons · overall AMBER
#     ● rework_rate    OK     base=0.101 → recent=0.108 (Δ+0.007, z=0.6, worse=↑)
#     ● catch_rate     AMBER  base=0.78 → recent=0.71 (Δ-0.07, z=2.1, worse=↓)
#     ○ override_rate  not enough baseline yet (n_baseline=3)
```
`report` exits **0 / 1 / 2** for ok / amber / red — gate it in cron or CI to get a real alert.

## How drift is judged (reproducible, not a black box)
The recent `recent_n` points vs the preceding `baseline_n`: a z-score on the recent mean in the
*bad* direction. `≥ amber_z` → amber, `≥ red_z` → red. Improvement never alarms. Every beacon
shows its baseline, recent, delta, and z — explainable, re-derivable from the store.

When the baseline has **zero variance** (a pinned/discretized metric) a z-test is undefined, so a
worsening move ≥ `degenerate_rel` (default 10%) of the level is flagged by *relative magnitude*
(the beacon says so), a smaller move is honestly `unknown`, and a ~zero level — having no scale —
is `unknown`. Non-finite values (`NaN`/`inf` from a broken upstream) are rejected at `record()`,
never silently scored as calm.

## Why it's *ours* (best-in-class on trust)
- **Honest by construction** — `unknown` until a real baseline exists; it does not manufacture an
  alarm (or a calm) from noise. (Your Lighthouse-beacon discipline, at org scale.)
- **Explainable** — no opaque anomaly score; every beacon names the signal, the window, and the z.
- **Composes** — `catch_rate` from [`loop-canary`](https://github.com/StellarRequiem) is a first-class
  signal, so reviewer-efficacy decay shows up here automatically. The oversight tools are one platform.

## Honest scope (stated, not hidden)
- It watches signals **you** define and feed — it doesn't invent quality metrics for your domain.
- Drift ≠ cause: a red beacon says *quality moved*, not *the AI did it*. It's an alert to look, not a verdict.
- z-thresholds are a policy choice (`--amber-z` / `--red-z` in the SDK); defaults are defensible, not universal.
- A **custom** signal with no declared direction defaults to "up=worse" but the beacon **flags it
  as assumed** — declare `--direction` so a "down=worse" metric isn't read backwards.
- The statistic is a **mean-based z-test**: a single outlier in a short recent window moves it, and
  significance scales with `recent_n` (more samples of a real shift → higher z). It's a tripwire to
  prompt a look, not a robust estimator — pair it with the raw delta it shows.

Part of the [StellarRequiem](https://github.com/StellarRequiem) oversight-layer tools. Code MIT.
