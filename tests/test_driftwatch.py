import random

from driftwatch.core import DriftWatch


def test_unknown_until_baseline(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", min_baseline=8, recent_n=4)
    for _ in range(5):
        dw.record("rework_rate", 0.1)
    a = dw.assess("rework_rate")
    assert a["level"] == "unknown" and a["confident"] is False


def test_stable_is_ok(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for _ in range(30):
        dw.record("rework_rate", 0.10)
    assert dw.assess("rework_rate")["level"] == "ok"


def test_up_signal_goes_red_on_degradation(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    rng = random.Random(0)
    for _ in range(24):
        dw.record("rework_rate", 0.10 + rng.uniform(-0.01, 0.01))
    for _ in range(6):
        dw.record("rework_rate", 0.30)
    a = dw.assess("rework_rate")
    assert a["direction"] == "up" and a["level"] == "red" and a["recent_mean"] > a["baseline_mean"]


def test_down_signal_goes_red_on_drop(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    rng = random.Random(1)
    for _ in range(24):
        dw.record("catch_rate", 0.80 + rng.uniform(-0.01, 0.01))
    for _ in range(6):
        dw.record("catch_rate", 0.40)
    a = dw.assess("catch_rate")
    assert a["direction"] == "down" and a["level"] == "red"


def test_improvement_does_not_alarm(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    rng = random.Random(2)
    for _ in range(24):
        dw.record("rework_rate", 0.30 + rng.uniform(-0.01, 0.01))
    for _ in range(6):
        dw.record("rework_rate", 0.05)        # getting better, not worse
    assert dw.assess("rework_rate")["level"] == "ok"


def test_flat_baseline_degenerate_is_unknown_not_red(tmp_path):
    # regression: a flat baseline (sd=0) carries no variance info — a move can't be standardized,
    # so the honest verdict is UNKNOWN (the delta is surfaced), never a false-RED.
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for _ in range(24):
        dw.record("catch_rate", 0.80)         # perfectly flat baseline (sd=0)
    for _ in range(6):
        dw.record("catch_rate", 0.7925)       # a move we cannot judge without spread
    a = dw.assess("catch_rate")
    assert a["level"] == "unknown" and a["delta"] is not None and a["level"] != "red"


# ── G4 regression tests (break-classes from the independent adversarial pass) ──

def test_g4_nonfinite_value_is_rejected(tmp_path):
    # HIGH: NaN/inf must never persist (they fall through z-comparisons to a false "ok")
    import pytest
    dw = DriftWatch(tmp_path / "s.jsonl")
    with pytest.raises(ValueError):
        dw.record("defect_rate", float("nan"))
    with pytest.raises(ValueError):
        dw.record("defect_rate", float("inf"))


def test_g4_tight_variance_real_drift_is_caught(tmp_path):
    # HIGH: a genuinely controlled low-variance metric making a small SUSTAINED move must fire —
    # the old relative noise floor masked exactly this (the silent-erosion case).
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=3, min_baseline=8)
    rng = random.Random(5)
    for _ in range(20):
        dw.record("catch_rate", 0.800 + rng.uniform(-0.0005, 0.0005))   # tight but real sd
    for _ in range(3):
        dw.record("catch_rate", 0.788)        # a real ~1.5% sustained drop
    assert dw.assess("catch_rate")["level"] == "red"


def test_g4_zero_centered_tiny_move_is_not_red(tmp_path):
    # MED: a metric legitimately centered on 0 must not false-RED on a trivial move
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for _ in range(24):
        dw.record("net_delta", 0.0, direction="up")
    for _ in range(6):
        dw.record("net_delta", 0.0001, direction="up")     # ~zero level → no scale → unknown, not red
    assert dw.assess("net_delta")["level"] != "red"


def test_g4_degenerate_baseline_large_move_is_flagged(tmp_path):
    # a pinned (zero-variance) metric making a LARGE relative move is still caught, by relative
    # magnitude — so a discretized/rounded metric isn't blind until it accumulates variance
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for _ in range(24):
        dw.record("defect_rate", 0.10)        # perfectly pinned baseline (sd=0)
    for _ in range(6):
        dw.record("defect_rate", 0.40)        # 4× jump — obvious drift
    assert dw.assess("defect_rate")["level"] == "red"


def test_g4_custom_signal_direction_flagged_assumed(tmp_path):
    # MED: a custom signal with no declared direction silently defaults to 'up' — surface it
    dw = DriftWatch(tmp_path / "s.jsonl", min_baseline=8, recent_n=4)
    for _ in range(20):
        dw.record("reviewer_thoroughness", 0.8)        # not built-in, no direction given
    assert dw.assess("reviewer_thoroughness")["direction_assumed"] is True
    # declaring it removes the flag
    dw2 = DriftWatch(tmp_path / "s2.jsonl", min_baseline=8, recent_n=4)
    for _ in range(20):
        dw2.record("reviewer_thoroughness", 0.8, direction="down")
    assert dw2.assess("reviewer_thoroughness")["direction_assumed"] is False


def test_direction_persists_across_instances(tmp_path):
    s = tmp_path / "s.jsonl"
    DriftWatch(s).record("custom_sig", 1.0, direction="down")
    assert DriftWatch(s).direction("custom_sig") == "down"


def test_signals_and_worst_level(tmp_path):
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=12, recent_n=4, min_baseline=8)
    for _ in range(20):
        dw.record("a", 0.1)
    dw.record("b", 0.2)
    assert set(dw.signals()) == {"a", "b"}
    assert dw.worst_level() in ("ok", "unknown")


# ── G4 round-2 regressions (second independent adversarial pass) ──

def test_g4r2_huge_finite_value_does_not_crash(tmp_path):
    # HIGH: (x-bm)**2 raises OverflowError on huge finite values, before any isfinite check
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for i in range(24):
        dw.record("m", 3e154 if i % 2 == 0 else 0.0)   # finite inputs; squared deviation overflows
    for _ in range(6):
        dw.record("m", 3e154)
    assert dw.assess("m")["level"] == "unknown"          # must not raise


def test_g4r2_direction_recovered_for_fresh_instance(tmp_path):
    # HIGH: a declared down=worse signal must not silently flip to "up" in a fresh process
    p = tmp_path / "s.jsonl"
    DriftWatch(p).record("rev_depth", 0.8, direction="down")
    dw2 = DriftWatch(p, baseline_n=20, recent_n=6, min_baseline=8)    # fresh instance (= new CLI process)
    for _ in range(23):
        dw2.record("rev_depth", 0.8)        # cron omits --direction
    for _ in range(6):
        dw2.record("rev_depth", 0.5)        # a real erosion (down=worse)
    a = dw2.assess("rev_depth")
    assert a["direction"] == "down" and a["level"] == "red"


def test_g4r2_tiny_real_sd_is_not_masked(tmp_path):
    # HIGH/MED: an absolute 1e-12 degeneracy cutoff ate a real tiny sd → masked drift. Use equality.
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=3, min_baseline=8)
    rng = random.Random(11)
    for _ in range(20):
        dw.record("defect_rate", 0.5 + rng.choice([2e-13, -2e-13]))   # tiny but REAL spread
    for _ in range(3):
        dw.record("defect_rate", 0.53)        # sustained +6% worse
    assert dw.assess("defect_rate")["level"] == "red"


def test_g4r2_torn_store_line_does_not_crash(tmp_path):
    p = tmp_path / "s.jsonl"
    dw = DriftWatch(p, min_baseline=8, recent_n=4)
    for _ in range(20):
        dw.record("rework_rate", 0.1)
    with p.open("a", encoding="utf-8") as f:
        f.write('{"signal": "rework_rate", "value": 0.4')   # torn trailing line
    assert dw.assess("rework_rate")["signal"] == "rework_rate"   # all read paths survive
    assert "rework_rate" in dw.signals()


def test_cli_reports_and_exit_code(tmp_path, capsys):
    from driftwatch.cli import main
    s = str(tmp_path / "s.jsonl")
    for _ in range(24):
        main(["--store", s, "record", "--signal", "rework_rate", "--value", "0.10"])
    for _ in range(6):
        main(["--store", s, "record", "--signal", "rework_rate", "--value", "0.40"])
    rc = main(["--store", s, "report"])
    assert "drift-watch" in capsys.readouterr().out
    assert rc in (1, 2)          # amber or red exit (gateable in cron/CI)
