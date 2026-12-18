#!/usr/bin/env python3
"""
data_inspection.py
==================
Inspect every original organizer file and print a structured report.
No data is modified. Output is printed to stdout and saved to
FULL_CODE/data_analysis/inspection_report.txt

Run from the teamID_H1 root:
    python FULL_CODE/data_analysis/data_inspection.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from io import StringIO

import numpy as np
import pandas as pd

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[2]          # teamID_H1/
DATA = ROOT / "data"
OUT  = Path(__file__).parent / "inspection_report.txt"

INTAKE_TRAIN = DATA / "intake_train.csv"
TRAIN_LABELS = DATA / "train_labels.csv"
INTAKE_TEST  = DATA / "intake_test.csv"
ARRIVAL_LOG  = DATA / "arrival_log.csv"
DEPARTMENTS  = DATA / "departments.csv"
RED_FLAGS    = DATA / "red_flag_codes.csv"

# ── Helpers ───────────────────────────────────────────────────────────────────
lines: list[str] = []


def p(*args, **kwargs):
    s = " ".join(str(a) for a in args)
    print(s, **kwargs)
    lines.append(s)


def banner(title: str):
    bar = "=" * 70
    p(bar)
    p(f"  {title}")
    p(bar)


def section(title: str):
    p()
    p("-" * 60)
    p(f"  {title}")
    p("-" * 60)


def inspect_df(df: pd.DataFrame, name: str, max_val_rows: int = 15):
    section(f"{name}  —  shape {df.shape}")
    p(f"  Columns ({len(df.columns)}): {list(df.columns)}")
    p()

    # dtypes
    p("  Dtypes:")
    for col, dt in df.dtypes.items():
        p(f"    {col:<30} {dt}")

    # null / missing
    p()
    p("  Missing values:")
    for col in df.columns:
        n = int(df[col].isna().sum())
        empty = int((df[col].astype(str).str.strip() == "").sum()) if df[col].dtype == object else 0
        pct = n / len(df) * 100
        flag = "  ← NOTE: >20% missing" if pct > 20 else ""
        p(f"    {col:<30} NaN={n:>6}  ({pct:5.1f}%)  empty_str={empty}{flag}")


def value_counts_top(df: pd.DataFrame, col: str, n: int = 15) -> str:
    vc = df[col].value_counts(dropna=False).head(n)
    rows = [f"    {str(v):<40} {c:>7}  ({c/len(df)*100:.1f}%)" for v, c in vc.items()]
    return "\n".join(rows)


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    banner("HC-01 DATA INSPECTION REPORT")
    p(f"  Generated from: {ROOT}")
    p()

    # ── 1. intake_train ───────────────────────────────────────────────────────
    train = pd.read_csv(INTAKE_TRAIN, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(train, "intake_train.csv")

    # Arrival timestamp range
    ts = pd.to_datetime(train["arrival_ts"], errors="coerce")
    p(f"\n  arrival_ts range: {ts.min()} → {ts.max()}")
    p(f"  Unique OPD dates: {ts.dt.date.nunique()}")

    # Numeric vital ranges (after coercion)
    section("intake_train — numeric vital ranges (raw, before cleaning)")
    for col in ["bp_systolic", "bp_diastolic", "pulse_bpm", "temp_c", "spo2_pct",
                "age_years", "age_months"]:
        vals = pd.to_numeric(train[col], errors="coerce").dropna()
        if len(vals):
            p(f"  {col:<20} n={len(vals):>7}  min={vals.min():.1f}  "
              f"p5={vals.quantile(.05):.1f}  median={vals.median():.1f}  "
              f"p95={vals.quantile(.95):.1f}  max={vals.max():.1f}")
        else:
            p(f"  {col:<20} all missing")

    # Categorical distributions
    section("intake_train — categorical distributions")
    for col in ["sex", "pregnant", "arrival_mode"]:
        p(f"\n  {col}:")
        p(value_counts_top(train, col, 10))

    # Chief complaint nulls / empty
    cc = train["chief_complaint"]
    cc_empty = int((cc.str.strip().isin(["", "-", ".", "?", "nan", "NA", "na"])).sum())
    p(f"\n  chief_complaint: total={len(cc)}  "
      f"empty/uninformative={cc_empty}  ({cc_empty/len(cc)*100:.1f}%)")

    # ── 2. train_labels ───────────────────────────────────────────────────────
    labels = pd.read_csv(TRAIN_LABELS, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(labels, "train_labels.csv")

    section("train_labels — triage_level distribution")
    p(value_counts_top(labels, "triage_level", 10))

    section("train_labels — department distribution")
    p(value_counts_top(labels, "department", 20))

    section("train_labels — true_emergency distribution")
    p(value_counts_top(labels, "true_emergency", 5))

    section("train_labels — assessable distribution")
    p(value_counts_top(labels, "assessable", 5))

    # Red-flag distribution
    section("train_labels — red_flag frequency (top 30)")
    all_flags: dict[str, int] = {}
    for raw in labels["red_flags"]:
        if raw.strip():
            for f in raw.split(";"):
                f = f.strip()
                if f:
                    all_flags[f] = all_flags.get(f, 0) + 1
    sorted_flags = sorted(all_flags.items(), key=lambda x: -x[1])
    n_with_flags = int((labels["red_flags"].str.strip() != "").sum())
    p(f"  Visits with ≥1 red flag: {n_with_flags}  ({n_with_flags/len(labels)*100:.1f}%)")
    p()
    for code, cnt in sorted_flags:
        p(f"  {code:<40} {cnt:>5}  ({cnt/len(labels)*100:.2f}%)")

    # Cross-tab: level × true_emergency
    section("train_labels — triage_level × true_emergency")
    ct = pd.crosstab(labels["triage_level"], labels["true_emergency"])
    p(ct.to_string())

    # Cross-tab: level × assessable
    section("train_labels — triage_level × assessable")
    ct2 = pd.crosstab(labels["triage_level"], labels["assessable"])
    p(ct2.to_string())

    # Train / val split preview (time-based 80/20)
    ts_sorted = pd.to_datetime(train["arrival_ts"], errors="coerce").sort_values()
    split_idx = int(len(ts_sorted) * 0.80)
    split_ts = ts_sorted.iloc[split_idx]
    p()
    section("Proposed time-based train/val split")
    p(f"  Total rows : {len(train)}")
    p(f"  Train (80%): {split_idx} rows  up to {split_ts}")
    p(f"  Val   (20%): {len(train) - split_idx} rows  from {split_ts}")

    # ── 3. intake_test ────────────────────────────────────────────────────────
    test = pd.read_csv(INTAKE_TEST, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(test, "intake_test.csv")
    ts_test = pd.to_datetime(test["arrival_ts"], errors="coerce")
    p(f"\n  arrival_ts range: {ts_test.min()} → {ts_test.max()}")

    # visit_id overlap
    train_ids = set(train["visit_id"])
    test_ids  = set(test["visit_id"])
    overlap   = train_ids & test_ids
    p(f"  visit_id overlap with train: {len(overlap)}")

    # ── 4. arrival_log ────────────────────────────────────────────────────────
    alog = pd.read_csv(ARRIVAL_LOG, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(alog, "arrival_log.csv")
    dates = pd.to_datetime(alog["opd_date"], errors="coerce").dt.date
    p(f"\n  OPD date range: {dates.min()} → {dates.max()}")
    p(f"  Unique OPD dates: {dates.nunique()}")
    daily = alog.groupby("opd_date").size()
    p(f"  Patients/day — min={daily.min()}  median={daily.median():.0f}  "
      f"mean={daily.mean():.1f}  max={daily.max()}")
    consult = pd.to_numeric(alog["consult_minutes"], errors="coerce").dropna()
    p(f"  consult_minutes — min={consult.min():.2f}  "
      f"median={consult.median():.2f}  max={consult.max():.2f}")

    # Overlap with train+test
    alog_ids = set(alog["visit_id"])
    train_in_alog = train_ids & alog_ids
    test_in_alog  = test_ids  & alog_ids
    p(f"  train visits in arrival_log : {len(train_in_alog)} / {len(train_ids)}")
    p(f"  test visits in arrival_log  : {len(test_in_alog)} / {len(test_ids)}")

    # ── 5. departments ────────────────────────────────────────────────────────
    dept = pd.read_csv(DEPARTMENTS, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(dept, "departments.csv")
    p()
    for _, row in dept.iterrows():
        p(f"  {row['department']}")

    # ── 6. red_flag_codes ─────────────────────────────────────────────────────
    rf = pd.read_csv(RED_FLAGS, dtype=str, keep_default_na=False, encoding="utf-8")
    inspect_df(rf, "red_flag_codes.csv")
    p(f"\n  Total red-flag codes: {len(rf)}")
    for _, row in rf.iterrows():
        p(f"  {row['code']}")

    # ── Summary ───────────────────────────────────────────────────────────────
    banner("INSPECTION SUMMARY")
    p(f"  intake_train rows  : {len(train):>7}")
    p(f"  train_labels rows  : {len(labels):>7}")
    p(f"  intake_test rows   : {len(test):>7}")
    p(f"  arrival_log rows   : {len(alog):>7}")
    p(f"  departments        : {len(dept):>7}")
    p(f"  red_flag_codes     : {len(rf):>7}")
    p()
    p("  ALIGNMENT CHECKS:")
    p(f"    train == labels row count : {len(train) == len(labels)}")
    p(f"    train visit_id == labels  : "
      f"{set(train['visit_id']) == set(labels['visit_id'])}")
    p(f"    test visit_id == sample   : "
      f"(see sample_submission comparison below)")
    p()
    sample_sub = pd.read_csv(ROOT / "sample_submission.csv", dtype=str,
                             keep_default_na=False, encoding="utf-8")
    p(f"    sample_submission rows    : {len(sample_sub)}")
    p(f"    test rows match sample    : {len(test) == len(sample_sub)}")
    p(f"    test IDs == sample IDs    : "
      f"{set(test['visit_id']) == set(sample_sub['visit_id'])}")

    # Save report
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    p()
    p(f"  Report saved to: {OUT}")


if __name__ == "__main__":
    main()
