"""
queue_simulation.py
==================
Event-driven simulation of the HC-01 OPD queue, comparing two service
policies over the organizer's arrival log:

  FCFS     — first-come-first-served (the hospital's current process):
             servers always take the earliest-arrived waiting patient.
  PRIORITY — clinical urgency first (our proposed queue):
             servers take the highest-priority (lowest level number) waiting
             patient; FIFO (arrival time) breaks ties within a level.

Data sources
------------
  data/arrival_log.csv           — arrival timestamps, token numbers and
                                   recorded consultation durations for every
                                   visit (30,327 rows across 38 OPD days).
  Triage levels:
    * train-set visits (2026-08-03 .. 08-29): ground-truth `triage_level`
      from data/train_labels.csv (labels exist for these days);
    * test-set visits  (2026-08-30 .. 09-09): our predicted level from
      submission/H1_predictions.csv (hidden truth not used);
    * predicted ABSTAIN rows → nurse-assessment lane (see below).

DOCUMENTED SIMULATION ASSUMPTIONS (the simulation is a queueing model,
NOT evidence of real clinical benefit):
  A1. Two doctors serve the OPD in parallel, one consultation each.
  A2. Consultation duration per patient = recorded consult_minutes (0.3-4.4).
  A3. Consultations are never interrupted; doctors pick a new patient only
      when free (mirrors the backend queue rules).
  A4. ABSTAIN/predicted-ABSTAIN cases first occupy a single nurse
      assessment station for NURSE_ASSESS_MINUTES (0.5 min ~ the ~30 s the
      problem statement allots to nurse triage), then re-enter the MAIN
      queue at an assessed level of 4 with arrival time = assessment
      completion (nurse decision itself is not modelled).
  A5. Waiting time = consultation start - arrival. Target wait per level
      uses the primer's target time-to-doctor (0/15/60/120/240 min).
  A6. No-shows, referrals out, breaks and shift changes are not modelled.

Outputs
-------
  Prints a per-policy summary; writes simulation_results.json next to this
  file (consumed by compare_fcfs.py and available to the demo frontend).

Run from teamID_H1/FULL_CODE:
    py -3 -m simulation.queue_simulation
"""
from __future__ import annotations

import heapq
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

import pandas as pd

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

ROOT       = Path(__file__).resolve().parents[2]
DATA       = ROOT / "data"
SUBMISSION = ROOT / "submission" / "H1_predictions.csv"
OUT_JSON   = Path(__file__).parent / "simulation_results.json"

N_DOCTORS              = 2          # problem statement: two doctors
NURSE_ASSESS_MINUTES   = 0.5        # A4: ~30 s of nurse triage time
ABSTAIN_ASSESSED_LEVEL = 4          # A4: post-assessment default level
# Primer Section 2 target time-to-doctor per level (minutes).
TARGET_MINUTES = {1: 0, 2: 15, 3: 60, 4: 120, 5: 240}

ASSUMPTIONS = [
    "A1 two doctors in parallel (problem statement)",
    "A2 consultation duration = recorded consult_minutes from arrival_log.csv",
    "A3 consultations are never interrupted; doctors take a new patient only when free",
    "A4 predicted-ABSTAIN cases: 0.5 min single nurse station, then re-enter the "
    f"main queue at Level {ABSTAIN_ASSESSED_LEVEL} (nurse decision not modelled)",
    "A5 waiting time = consultation start - arrival; level wait targets are the "
    "primer's target time-to-doctor (0/15/60/120/240 min)",
    "A6 no-shows, referrals, breaks and shift changes are not modelled",
    "levels source: ground-truth labels on train days, our predictions on test days",
]


# ── Level sourcing ────────────────────────────────────────────────────────────
def load_levels() -> tuple[dict[str, tuple[int, bool]], dict]:
    """
    Returns {visit_id: (level, abstain)} and provenance counts.
    Train visits use ground-truth labels; test visits use our submission
    predictions (ABSTAIN kept as a lane marker, not a level).
    """
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")
    sub = pd.read_csv(SUBMISSION, dtype=str,
                      keep_default_na=False, encoding="utf-8")

    levels: dict[str, tuple[int, bool]] = {}
    prov = {"ground_truth_levels": 0, "predicted_levels": 0,
            "predicted_abstain": 0}
    for vid, lvl in zip(labels["visit_id"], labels["triage_level"]):
        levels[vid] = (int(lvl), False)
        prov["ground_truth_levels"] += 1
    for vid, lvl in zip(sub["visit_id"], sub["triage_level"]):
        if vid in levels:
            continue
        if lvl == "ABSTAIN":
            levels[vid] = (ABSTAIN_ASSESSED_LEVEL, True)
            prov["predicted_abstain"] += 1
        else:
            levels[vid] = (int(lvl), False)
            prov["predicted_levels"] += 1
    return levels, prov


# ── Core simulation ───────────────────────────────────────────────────────────
def simulate_day(arrivals: list[dict], policy: str) -> dict:
    """
    Simulate one OPD day.
      arrivals: sorted list of dicts with keys
                ts (datetime), consult (float minutes), level (int), abstain (bool)
      policy:   'fcfs' | 'priority'
    Returns per-day metrics dict.
    """
    arrivals = sorted(arrivals, key=lambda a: (a["ts"], a["token"]))
    heap: list[tuple] = []            # (sort_key..., visit_id)
    busy_until = [None] * N_DOCTORS   # None = free
    nurse_free: Optional[pd.Timestamp] = None
    pending_nurse: list[tuple] = []   # (completion_ts, token, vid, consult)

    waits: list[tuple[str, int, float]] = []        # (vid, level, wait)
    queue_len_series: list[tuple[float, int]] = []  # (minutes-since-day-start, len)
    urgent_blocked = 0
    reassess_alerts = 0
    t = arrivals[0]["ts"]
    day_start = t
    i = 0
    n = len(arrivals)

    def push_waiting(item: dict, effective_ts) -> None:
        if policy == "priority":
            heapq.heappush(heap, (item["level"], effective_ts, item["token"], item["visit_id"]))
        else:  # fcfs
            heapq.heappush(heap, (effective_ts, item["token"], item["visit_id"]))

    def record_start(vid: str, level: int, arrival_ts, start_ts) -> None:
        nonlocal reassess_alerts
        wait = (start_ts - arrival_ts).total_seconds() / 60.0
        waits.append((vid, level, wait))
        if wait > TARGET_MINUTES[level]:
            reassess_alerts += 1

    while True:
        # admit all arrivals up to now
        while i < n and arrivals[i]["ts"] <= t:
            a = arrivals[i]
            if a["abstain"]:
                # A4: nurse assessment lane first
                base = nurse_free if nurse_free is not None and nurse_free > t else t
                nurse_free = base + pd.Timedelta(minutes=NURSE_ASSESS_MINUTES)
                pending_nurse.append((nurse_free, a["token"], a["visit_id"],
                                      a["consult"], a["ts"]))
            else:
                push_waiting(a, a["ts"])
                if a["level"] <= 2 and all(b is not None for b in busy_until):
                    urgent_blocked += 1
            i += 1

        # nurse assessments completing -> re-enter main queue (A4)
        due = [p for p in pending_nurse if p[0] <= t]
        if due:
            pending_nurse = [p for p in pending_nurse if p[0] > t]
            for comp_ts, token, vid, consult, arrival_ts in due:
                if policy == "priority":
                    entry = (ABSTAIN_ASSESSED_LEVEL, comp_ts, token, vid)
                else:
                    entry = (comp_ts, token, vid)
                heapq.heappush(heap, entry)
                # carry arrival/policy metadata via parallel dict
                meta[vid] = (arrival_ts, consult)

        # serve patients while a doctor is free and someone is waiting
        for slot in range(N_DOCTORS):
            while busy_until[slot] is None and heap:
                top = heapq.heappop(heap)
                vid = top[-1]
                arrival_ts, consult = meta[vid]
                start = t
                record_start(vid, top[0] if policy == "priority" else meta_level[vid],
                             arrival_ts, start)
                busy_until[slot] = t + pd.Timedelta(minutes=consult)
                del meta[vid]

        queue_len_series.append(
            ((t - day_start).total_seconds() / 60.0, len(heap) + len(pending_nurse)))

        # advance time to the next event
        candidates = []
        if i < n:
            candidates.append(arrivals[i]["ts"])
        for b in busy_until:
            if b is not None:
                candidates.append(b)
        if pending_nurse:
            candidates.append(min(p[0] for p in pending_nurse))
        if not candidates:
            break
        nxt = min(candidates)
        if nxt <= t:                    # at least one server just freed at t
            # free servers whose busy_until <= nxt
            for slot in range(N_DOCTORS):
                if busy_until[slot] is not None and busy_until[slot] <= nxt:
                    busy_until[slot] = None
            t = nxt
            continue
        for slot in range(N_DOCTORS):
            if busy_until[slot] is not None and busy_until[slot] <= nxt:
                busy_until[slot] = None
        t = nxt

    # flatten waits
    per_level: dict[int, list[float]] = defaultdict(list)
    all_waits = [w for _, _, w in waits]
    for _, lvl, w in waits:
        per_level[lvl].append(w)
    ql = [q for _, q in queue_len_series]
    return {
        "patients_served": len(waits),
        "mean_wait_minutes": round(sum(all_waits) / len(all_waits), 2) if all_waits else 0.0,
        "max_wait_minutes": round(max(all_waits), 2) if all_waits else 0.0,
        "mean_queue_length": round(sum(ql) / len(ql), 2) if ql else 0.0,
        "max_queue_length": max(ql) if ql else 0,
        "reassessment_alerts": reassess_alerts,
        "urgent_blocked_arrivals": urgent_blocked,
        "per_level": {
            str(lvl): {
                "n": len(v),
                "mean_wait_minutes": round(sum(v) / len(v), 2),
                "max_wait_minutes": round(max(v), 2),
                "target_minutes": TARGET_MINUTES[lvl],
                "share_within_target": round(
                    sum(1 for w in v if w <= TARGET_MINUTES[lvl]) / len(v), 4),
            }
            for lvl, v in sorted(per_level.items())
        },
        "wait_series_minutes": [round(w, 2) for _, _, w in waits][:4000],
    }


# NOTE: `meta`/`meta_level` are per-day dicts; declared inside run() and
# passed via closure. Kept module-level only for testability of simulate_day
# through the wrapper below.
meta: dict[str, tuple] = {}
meta_level: dict[str, int] = {}


def run_simulation() -> dict:
    global meta, meta_level
    alog = pd.read_csv(DATA / "arrival_log.csv", dtype=str,
                       keep_default_na=False, encoding="utf-8")
    alog["ts"] = pd.to_datetime(alog["arrival_ts"], errors="coerce")
    alog["consult"] = pd.to_numeric(alog["consult_minutes"], errors="coerce")
    alog["token"] = pd.to_numeric(alog["token_no"], errors="coerce").astype("Int64")
    levels, prov = load_levels()

    rows = []
    missing = 0
    for r in alog.itertuples(index=False):
        info = levels.get(r.visit_id)
        if info is None or pd.isna(r.ts) or pd.isna(r.consult):
            missing += 1
            continue
        lvl, abstain = info
        rows.append({
            "visit_id": r.visit_id, "opd_date": r.opd_date,
            "ts": r.ts, "consult": float(r.consult),
            "token": int(r.token) if not pd.isna(r.token) else 0,
            "level": lvl, "abstain": abstain,
        })
    print(f"  arrival rows: {len(alog)}  usable: {len(rows)}  missing level/ts: {missing}")
    print(f"  level provenance: {prov}")

    days = sorted({r["opd_date"] for r in rows})
    results = {"assumptions": ASSUMPTIONS,
               "n_doctors": N_DOCTORS,
               "nurse_assess_minutes": NURSE_ASSESS_MINUTES,
               "level_provenance": prov,
               "days_simulated": len(days),
               "patients_simulated": len(rows)}

    for policy in ("fcfs", "priority"):
        meta, meta_level = {}, {}
        day_metrics = []
        agg = {"patients_served": 0}
        for d in days:
            meta = {r["visit_id"]: (r["ts"], r["consult"]) for r in rows if r["opd_date"] == d}
            meta_level = {r["visit_id"]: r["level"] for r in rows if r["opd_date"] == d}
            m = simulate_day([r for r in rows if r["opd_date"] == d], policy)
            day_metrics.append({"opd_date": d, **{k: v for k, v in m.items()
                                                  if k != "wait_series_minutes"}})
            agg["patients_served"] += m["patients_served"]
        results[policy] = {
            "total_patients_served": agg["patients_served"],
            "per_day": day_metrics,
        }
    return results


def summarise_policy(results: dict, policy: str) -> dict:
    """Aggregate per-day metrics into one overall summary for a policy."""
    days = results[policy]["per_day"]
    served = [d["patients_served"] for d in days]
    # weighted means across days
    tot = sum(served)
    mean_wait = round(sum(d["mean_wait_minutes"] * d["patients_served"]
                           for d in days) / tot, 2)
    max_wait = round(max(d["max_wait_minutes"] for d in days), 2)
    mean_ql = round(sum(d["mean_queue_length"] for d in days) / len(days), 2)
    max_ql = max(d["max_queue_length"] for d in days)
    alerts = sum(d["reassessment_alerts"] for d in days)
    blocked = sum(d["urgent_blocked_arrivals"] for d in days)
    # per-level aggregation across days
    per_level: dict[int, list] = defaultdict(list)
    for d in days:
        for lvl_str, s in d["per_level"].items():
            per_level[int(lvl_str)].append(s)
    per_level_out = {}
    for lvl, parts in sorted(per_level.items()):
        n = sum(p["n"] for p in parts)
        mean_lw = round(sum(p["mean_wait_minutes"] * p["n"] for p in parts) / n, 2)
        max_lw = round(max(p["max_wait_minutes"] for p in parts), 2)
        within = round(sum(p["share_within_target"] * p["n"] for p in parts) / n, 4)
        per_level_out[str(lvl)] = {
            "n": n, "mean_wait_minutes": mean_lw, "max_wait_minutes": max_lw,
            "target_minutes": TARGET_MINUTES[lvl],
            "share_within_target": within,
        }
    return {
        "days": len(days),
        "patients_served": tot,
        "mean_wait_minutes": mean_wait,
        "max_wait_minutes": max_wait,
        "mean_queue_length": mean_ql,
        "max_queue_length": max_ql,
        "reassessment_alerts_total": alerts,
        "urgent_blocked_arrivals_total": blocked,
        "per_level": per_level_out,
    }


def main() -> None:
    print("=" * 66)
    print("  HC-01 QUEUE SIMULATION — FCFS vs PRIORITY (2 doctors)")
    print("=" * 66)
    results = run_simulation()

    summary = {
        "assumptions": results["assumptions"],
        "level_provenance": results["level_provenance"],
        "days_simulated": results["days_simulated"],
        "patients_simulated": results["patients_simulated"],
        "fcfs": summarise_policy(results, "fcfs"),
        "priority": summarise_policy(results, "priority"),
    }
    results["summary"] = summary
    OUT_JSON.write_text(json.dumps(results, indent=2), encoding="utf-8")

    for policy in ("fcfs", "priority"):
        s = summary[policy]
        print(f"\n  POLICY: {policy.upper()}")
        print(f"    patients served        : {s['patients_served']}")
        print(f"    mean wait (min)        : {s['mean_wait_minutes']}")
        print(f"    max wait (min)         : {s['max_wait_minutes']}")
        print(f"    mean / max queue length: {s['mean_queue_length']} / {s['max_queue_length']}")
        print(f"    reassessment alerts    : {s['reassessment_alerts_total']}")
        print(f"    urgent blocked arrivals: {s['urgent_blocked_arrivals_total']}")
        print("    per-level waits:")
        for lvl, v in s["per_level"].items():
            print(f"      L{lvl}: n={v['n']:>5}  mean={v['mean_wait_minutes']:>7.2f}  "
                  f"max={v['max_wait_minutes']:>7.2f}  "
                  f"within-target={v['share_within_target']*100:>5.1f}%  "
                  f"(target {v['target_minutes']} min)")

    print("\n  Results written to:", OUT_JSON)
    print("\n  NOTE: this is a queueing model under documented assumptions;")
    print("  it does NOT prove real-world clinical benefit.")


if __name__ == "__main__":
    main()
