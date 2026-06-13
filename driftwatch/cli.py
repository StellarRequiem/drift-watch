"""drift-watch CLI — record quality signals, beacon the drift.

    drift-watch record --signal rework_rate --value 0.12
    drift-watch record --signal catch_rate  --value 0.61      # direction known (down=worse)
    drift-watch report
    drift-watch assess --signal rework_rate
"""
from __future__ import annotations

import argparse
import json

from .core import DriftWatch

DOT = {"red": "●", "amber": "●", "ok": "●", "unknown": "○"}


def _line(b: dict) -> str:
    assumed = "  [dir=↑ assumed — set --direction]" if b.get("direction_assumed") else ""
    if not b["confident"]:
        d = f" (Δ{b['delta']:+})" if b.get("delta") is not None else ""
        return f"  ○ {b['signal']:<18} {b['reason']}{d} (n_baseline={b['n_baseline']}){assumed}"
    arrow = "↑" if b["direction"] == "up" else "↓"
    ztxt = f"z={b['z']}" if b.get("z") is not None else (b.get("reason") or "degenerate")
    return (f"  {DOT[b['level']]} {b['signal']:<18} {b['level'].upper():<7} "
            f"base={b['baseline_mean']} → recent={b['recent_mean']} "
            f"(Δ{b['delta']:+}, {ztxt}, worse={arrow}){assumed}")


def format_report(dw: DriftWatch) -> str:
    bs = dw.beacons()
    lines = [f"drift-watch — work-quality beacons · overall {dw.worst_level().upper()}"]
    if not bs:
        lines.append("  (no signals recorded yet)")
    lines += [_line(b) for b in bs]
    return "\n".join(lines)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="drift-watch",
        description="Early-warning for silent work-quality erosion as a workforce adopts AI.")
    p.add_argument("--store", default="drift-watch.store.jsonl")
    sub = p.add_subparsers(dest="cmd", required=True)

    rec = sub.add_parser("record", help="record a quality-signal observation")
    rec.add_argument("--signal", required=True)
    rec.add_argument("--value", type=float, required=True)
    rec.add_argument("--direction", choices=["up", "down"], help="which way is worse (defaults known per signal)")
    rec.add_argument("--ts")

    rp = sub.add_parser("report", help="the beacon board (all signals, green/amber/red)")
    rp.add_argument("--json", action="store_true")

    ass = sub.add_parser("assess", help="assess one signal in detail")
    ass.add_argument("--signal", required=True)

    args = p.parse_args(argv)
    dw = DriftWatch(args.store)

    if args.cmd == "record":
        dw.record(args.signal, args.value, ts=args.ts, direction=args.direction)
        print(f"recorded {args.signal}={args.value}")
        return 0
    if args.cmd == "report":
        print(json.dumps(dw.beacons(), indent=2) if args.json else format_report(dw))
        # exit code reflects the worst beacon: 0 ok/unknown, 1 amber, 2 red — gateable in CI/cron
        return {"red": 2, "amber": 1}.get(dw.worst_level(), 0)
    if args.cmd == "assess":
        print(json.dumps(dw.assess(args.signal), indent=2))
        return 0
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
