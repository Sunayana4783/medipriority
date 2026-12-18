"""
compare_fcfs.py
===============
Compares the existing FCFS process with the proposed priority queue.

Three measurement tracks:
  1. RECORDED FCFS  — empirical waits straight from arrival_log.csv
     (fcfs_consult_start_ts - arrival_ts). This is what patients actually
     experience today under first-come-first-served; no simulation involved.
  2. SIMULATED FCFS — our event-driven model of the same policy (validation:
     it should track the recorded values closely).
  3. SIMULATED PRIORITY — the same arrivals/durations served by clinical
     urgency first (from simulation_results.json).

Outputs (next to this file):
  comparison_report.json  — full report incl. Recharts-ready series
  comparison_chart.png   — mean wait per level: recorded FCFS vs priority

All results come from synthetic data under documented assumptions; the
comparison does NOT establish real-world clinical benefit.

Run from teamID_H1/FULL_CODE:
    py -3 -m simulation.compare_fcfs
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

ROOT        = Path(__file__).resolve().parents[2]
DATA        = ROOT / "data"
SIM_RESULTS = Path(__file__).parent / "simulation_results.json"
OUT_JSON    = Path(__file__).parent / "comparison_report.json"
OUT_PNG     = Path(__file__).parent / "comparison_chart.png"

from simulation.queue_simulation import (  # noqa: E402
    TARGET_MINUTES, load_levels,
)


def recorded_fcfs_stats() -> tuple[dict, dict]:
    """
    Empirical FCFS waits from the arrival log, overall and per level.
    Returns (overall, per_level) dicts.
    """
    alog = pd.read_csv(DATA / "arrival_log.csv", dtype=str,
                       keep_default_na=False, encoding="utf-8")
    alog["arrival"] = pd.to_datetime(alog["arrival_ts"], errors="coerce")
    alog["fcfs_start"] = pd.to_datetime(alog["fcfs_consult_start_ts"],
                                        errors="coerce")
    levels, _ = load_levels()

    waits: list[tuple[int, float]] = []
    unmatched = 0
    for r in alog.itertuples(index=False):
        info = levels.get(r.visit_id)
        if info is None or pd.isna(r.arrival) or pd.isna(r.fcfs_start):
            unmatched += 1
            continue
        lvl, _abstain = info
        wait = (r.fcfs_start - r.arrival).total_seconds() / 60.0
        if wait < 0:
            wait = 0.0
        waits.append((lvl, wait))

    per_level: dict[int, list[float]] = defaultdict(list)
    for lvl, w in waits:
        per_level[lvl].append(w)
    all_w = [w for _, w in waits]

    overall = {
        "n": len(waits),
        "unmatched_rows": unmatched,
        "mean_wait_minutes": round(sum(all_w) / len(all_w), 2),
        "max_wait_minutes": round(max(all_w), 2),
    }
    per_level_out = {
        str(l): {
            "n": len(v),
            "mean_wait_minutes": round(sum(v) / len(v), 2),
            "max_wait_minutes": round(max(v), 2),
            "share_within_target": round(
                sum(1 for w in v if w <= TARGET_MINUTES[l]) / len(v), 4),
        }
        for l, v in sorted(per_level.items())
    }
    return overall, per_level_out


def main() -> None:
    print("=" * 66)
    print("  FCFS vs PRIORITY — WAITING-TIME COMPARISON")
    print("=" * 66)

    rec_overall, rec_per_level = recorded_fcfs_stats()
    sim = json.loads(SIM_RESULTS.read_text(encoding="utf-8"))
    fcfs_sum = sim["summary"]["fcfs"]
    prio_sum = sim["summary"]["priority"]

    print("\n  1) RECORDED FCFS (empirical, from arrival_log.csv)")
    print(f"     patients={rec_overall['n']}  unmatched={rec_overall['unmatched_rows']}")
    print(f"     mean wait={rec_overall['mean_wait_minutes']} min  "
          f"max wait={rec_overall['max_wait_minutes']} min")
    for lvl, v in rec_per_level.items():
        print(f"       L{lvl}: n={v['n']:>5}  mean={v['mean_wait_minutes']:>7.2f}  "
              f"max={v['max_wait_minutes']:>7.2f}  "
              f"within-target={v['share_within_target']*100:>5.1f}%")

    print("\n  2) SIMULATED FCFS (validation against recorded values)")
    print(f"     mean wait={fcfs_sum['mean_wait_minutes']} min  "
          f"max wait={fcfs_sum['max_wait_minutes']} min")
    print("     per-level:")
    for lvl, v in fcfs_sum["per_level"].items():
        print(f"       L{lvl}: mean={v['mean_wait_minutes']:>7.2f}  "
              f"max={v['max_wait_minutes']:>7.2f}  "
              f"within-target={v['share_within_target']*100:>5.1f}%")

    print("\n  3) SIMULATED PRIORITY (urgency first, FIFO within level)")
    print(f"     mean wait={prio_sum['mean_wait_minutes']} min  "
          f"max wait={prio_sum['max_wait_minutes']} min")
    print("     per-level:")
    for lvl, v in prio_sum["per_level"].items():
        print(f"       L{lvl}: mean={v['mean_wait_minutes']:>7.2f}  "
              f"max={v['max_wait_minutes']:>7.2f}  "
              f"within-target={v['share_within_target']*100:>5.1f}%")

    # ── Deltas: recorded FCFS -> simulated priority ───────────────────────────
    print("\n  4) DELTAS (recorded FCFS -> simulated priority)")
    delta_overall_mean = round(
        prio_sum["mean_wait_minutes"] - rec_overall["mean_wait_minutes"], 2)
    print(f"     overall mean wait: {rec_overall['mean_wait_minutes']} -> "
          f"{prio_sum['mean_wait_minutes']} min (delta {delta_overall_mean:+.2f})")
    per_level_delta = {}
    for lvl in map(str, sorted(TARGET_MINUTES)):
        rec = rec_per_level[lvl]["mean_wait_minutes"]
        pri = prio_sum["per_level"][lvl]["mean_wait_minutes"]
        rec_within = rec_per_level[lvl]["share_within_target"]
        pri_within = prio_sum["per_level"][lvl]["share_within_target"]
        per_level_delta[lvl] = {
            "recorded_fcfs_mean": rec,
            "simulated_priority_mean": pri,
            "delta_mean": round(pri - rec, 2),
            "recorded_within_target": rec_within,
            "priority_within_target": pri_within,
        }
        print(f"     L{lvl}: mean {rec:>7.2f} -> {pri:>7.2f} "
              f"(delta {pri - rec:+7.2f} min)   "
              f"within-target {rec_within*100:>5.1f}% -> {pri_within*100:>5.1f}%")

    # Recharts-ready series for the demo frontend
    chart_series = [
        {"level": f"L{lvl}",
         "recordedFcfsMeanWait": rec_per_level[lvl]["mean_wait_minutes"],
         "priorityMeanWait": prio_sum["per_level"][lvl]["mean_wait_minutes"]}
        for lvl in map(str, sorted(TARGET_MINUTES))
    ]

    report = {
        "assumptions": sim["summary"]["assumptions"],
        "level_provenance": sim["summary"]["level_provenance"],
        "recorded_fcfs": {"overall": rec_overall, "per_level": rec_per_level},
        "simulated_fcfs": fcfs_sum,
        "simulated_priority": prio_sum,
        "deltas": {"overall_mean_wait_delta": delta_overall_mean,
                    "per_level": per_level_delta},
        "recharts_series": chart_series,
        "disclaimer": (
            "Synthetic data; queueing model under documented assumptions. "
            "Simulation compares service ORDERING policies under identical "
            "recorded arrival and consultation durations; it does not prove "
            "real-world clinical benefit."),
    }
    OUT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # ── PNG chart ─────────────────────────────────────────────────────────────
    levels_lbl = [c["level"] for c in chart_series]
    x = range(len(levels_lbl))
    w = 0.38
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar([i - w / 2 for i in x],
           [c["recordedFcfsMeanWait"] for c in chart_series],
           width=w, label="Recorded FCFS (arrival log)", color="#90a4ae")
    ax.bar([i + w / 2 for i in x],
           [c["priorityMeanWait"] for c in chart_series],
           width=w, label="Simulated priority queue", color="#0d47a1")
    ax.set_xticks(list(x))
    ax.set_xticklabels(levels_lbl)
    ax.set_ylabel("Mean wait (minutes)")
    ax.set_title("Mean waiting time by triage level — FCFS vs priority queue\n"
                 "(synthetic data; queueing simulation, not clinical evidence)")
    ax.legend()
    plt.tight_layout()
    fig.savefig(OUT_PNG, dpi=120)
    plt.close(fig)

    print(f"\n  Report: {OUT_JSON}")
    print(f"  Chart : {OUT_PNG}")


if __name__ == "__main__":
    main()
