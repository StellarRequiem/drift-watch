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


def test_flat_baseline_tiny_move_is_not_red(tmp_path):
    # regression: a flat baseline (sd≈0) must not make a noise-level move infinitely significant
    dw = DriftWatch(tmp_path / "s.jsonl", baseline_n=20, recent_n=6, min_baseline=8)
    for _ in range(24):
        dw.record("catch_rate", 0.80)         # perfectly flat baseline
    for _ in range(6):
        dw.record("catch_rate", 0.7925)       # 0.0075 drop = noise, must stay ok
    a = dw.assess("catch_rate")
    assert a["level"] == "ok" and a["z"] is not None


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
