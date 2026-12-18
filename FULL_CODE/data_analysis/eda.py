#!/usr/bin/env python3
"""
eda.py
======
Exploratory data analysis — produces statistics and figures that
directly inform preprocessing and feature-engineering decisions.

Figures are saved to FULL_CODE/data_analysis/figures/
Text summary is printed and saved to FULL_CODE/data_analysis/eda_summary.txt

Run from the teamID_H1 root:
    python FULL_CODE/data_analysis/eda.py
"""
from __future__ import annotations

import re
import os
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")          # non-interactive backend — no display needed
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

# ── Paths ─────────────────────────────────────────────────────────────────────
ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
FIGS   = Path(__file__).parent / "figures"
FIGS.mkdir(exist_ok=True)

TRAIN  = DATA / "intake_train.csv"
LABELS = DATA / "train_labels.csv"
TEST   = DATA / "intake_test.csv"
ALOG   = DATA / "arrival_log.csv"

lines: list[str] = []


def p(*args):
    s = " ".join(str(a) for a in args)
    print(s)
    lines.append(s)


def banner(t):
    bar = "=" * 65
    p(bar); p(f"  {t}"); p(bar)


def section(t):
    p(); p("-" * 55); p(f"  {t}"); p("-" * 55)


# ── Load ──────────────────────────────────────────────────────────────────────
def load_data():
    train  = pd.read_csv(TRAIN,  dtype=str, keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(LABELS, dtype=str, keep_default_na=False, encoding="utf-8")
    test   = pd.read_csv(TEST,   dtype=str, keep_default_na=False, encoding="utf-8")
    alog   = pd.read_csv(ALOG,   dtype=str, keep_default_na=False, encoding="utf-8")

    merged = train.merge(labels, on="visit_id", how="inner")
    merged["triage_level"]  = merged["triage_level"].astype(int)
    merged["true_emergency"]= merged["true_emergency"].astype(int)
    merged["assessable"]    = merged["assessable"].astype(int)
    merged["arrival_ts"]    = pd.to_datetime(merged["arrival_ts"], errors="coerce")
    return train, labels, merged, test, alog


# ── Vital cleaning (mirrors baseline logic) ───────────────────────────────────
def clean_vitals_for_eda(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=df.index)

    # BP
    s = pd.to_numeric(df["bp_systolic"],  errors="coerce")
    d = pd.to_numeric(df["bp_diastolic"], errors="coerce")
    swap = (s.notna() & d.notna() & (s < d))
    s_c = s.where(~swap, d)
    d_c = d.where(~swap, s)
    out["sbp"]  = s_c.where((s_c >= 50) & (s_c <= 260))
    out["dbp"]  = d_c.where((d_c >= 20) & (d_c <= 160))

    # Pulse
    p_v = pd.to_numeric(df["pulse_bpm"], errors="coerce")
    out["hr"]   = p_v.where((p_v >= 25) & (p_v <= 250))

    # Temperature (°C; convert if looks like °F)
    t = pd.to_numeric(df["temp_c"], errors="coerce")
    t = t.where(~((t >= 86) & (t <= 113)), (t - 32) * 5 / 9)
    out["temp"] = t.where((t >= 30) & (t <= 45))

    # SpO2
    sp = pd.to_numeric(df["spo2_pct"], errors="coerce")
    out["spo2"] = sp.where((sp >= 50) & (sp <= 100))

    # Age
    age_y = pd.to_numeric(df["age_years"],  errors="coerce")
    age_m = pd.to_numeric(df["age_months"], errors="coerce")
    out["age"] = age_m / 12.0
    out["age"] = out["age"].where(out["age"].notna(), age_y)

    return out


# ── Figures ───────────────────────────────────────────────────────────────────
def fig_triage_distribution(merged):
    fig, ax = plt.subplots(figsize=(7, 4))
    vc = merged["triage_level"].value_counts().sort_index()
    bars = ax.bar([str(x) for x in vc.index], vc.values,
                  color=["#d32f2f","#e64a19","#f57c00","#388e3c","#1565c0"])
    ax.set_xlabel("Triage Level"); ax.set_ylabel("Count")
    ax.set_title("Triage Level Distribution (Training Set)")
    for b in bars:
        ax.text(b.get_x() + b.get_width()/2, b.get_height() + 30,
                f"{int(b.get_height()):,}", ha="center", va="bottom", fontsize=9)
    plt.tight_layout()
    fig.savefig(FIGS / "01_triage_distribution.png", dpi=120)
    plt.close(fig)
    return vc


def fig_department_distribution(merged):
    fig, ax = plt.subplots(figsize=(10, 5))
    vc = merged["department"].value_counts()
    ax.barh(vc.index, vc.values, color="#1976d2")
    ax.set_xlabel("Count")
    ax.set_title("Department Distribution (Training Set)")
    plt.tight_layout()
    fig.savefig(FIGS / "02_department_distribution.png", dpi=120)
    plt.close(fig)
    return vc


def fig_red_flag_frequency(labels):
    all_flags: Counter = Counter()
    for raw in labels["red_flags"]:
        if raw.strip():
            for f in raw.strip().split(";"):
                f = f.strip()
                if f:
                    all_flags[f] += 1
    if not all_flags:
        return all_flags
    codes, counts = zip(*sorted(all_flags.items(), key=lambda x: -x[1]))
    fig, ax = plt.subplots(figsize=(12, 6))
    ax.barh(list(codes), list(counts), color="#c62828")
    ax.invert_yaxis()
    ax.set_xlabel("Count")
    ax.set_title("Red-Flag Code Frequency (Training Set)")
    plt.tight_layout()
    fig.savefig(FIGS / "03_red_flag_frequency.png", dpi=120)
    plt.close(fig)
    return all_flags


def fig_vital_distributions(vitals_clean):
    fig, axes = plt.subplots(2, 3, figsize=(14, 8))
    specs = [
        ("sbp",  "Systolic BP (mmHg)",   "steelblue"),
        ("dbp",  "Diastolic BP (mmHg)",  "cornflowerblue"),
        ("hr",   "Pulse (bpm)",          "darkorange"),
        ("temp", "Temperature (°C)",     "tomato"),
        ("spo2", "SpO2 (%)",             "mediumseagreen"),
        ("age",  "Age (years)",          "mediumpurple"),
    ]
    for ax, (col, label, color) in zip(axes.flatten(), specs):
        vals = vitals_clean[col].dropna()
        ax.hist(vals, bins=50, color=color, edgecolor="white", linewidth=0.3)
        ax.set_title(label); ax.set_ylabel("Count")
        ax.text(0.97, 0.95, f"n={len(vals):,}", transform=ax.transAxes,
                ha="right", va="top", fontsize=8)
    plt.suptitle("Cleaned Vital-Sign Distributions (Training Set)", y=1.01)
    plt.tight_layout()
    fig.savefig(FIGS / "04_vital_distributions.png", dpi=120, bbox_inches="tight")
    plt.close(fig)


def fig_missing_vitals(merged):
    vital_cols = ["bp_systolic","bp_diastolic","pulse_bpm","temp_c","spo2_pct"]
    miss_pct = []
    for col in vital_cols:
        vals = pd.to_numeric(merged[col], errors="coerce")
        pct  = vals.isna().mean() * 100
        miss_pct.append(pct)
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(vital_cols, miss_pct, color="#78909c")
    ax.set_ylabel("Missing (%)")
    ax.set_title("Missing Rate per Vital Sign (raw, Training Set)")
    ax.set_xticklabels(vital_cols, rotation=20, ha="right")
    for i, v in enumerate(miss_pct):
        ax.text(i, v + 0.3, f"{v:.1f}%", ha="center", fontsize=9)
    plt.tight_layout()
    fig.savefig(FIGS / "05_missing_vitals.png", dpi=120)
    plt.close(fig)
    return dict(zip(vital_cols, miss_pct))


def fig_level_by_emergency(merged):
    ct = pd.crosstab(merged["triage_level"], merged["true_emergency"],
                     normalize="index") * 100
    ct.plot(kind="bar", figsize=(7, 4), color=["#43a047","#e53935"],
            edgecolor="white")
    plt.xlabel("Triage Level"); plt.ylabel("% of level")
    plt.title("Emergency Status by Triage Level")
    plt.legend(["Non-emergency","Emergency"], loc="upper right")
    plt.xticks(rotation=0)
    plt.tight_layout()
    plt.savefig(FIGS / "06_level_by_emergency.png", dpi=120)
    plt.close()


def fig_arrival_pattern(alog):
    alog2 = alog.copy()
    alog2["arrival_ts"] = pd.to_datetime(alog2["arrival_ts"], errors="coerce")
    alog2["hour"] = alog2["arrival_ts"].dt.hour
    hourly = alog2.groupby("hour").size()
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.bar(hourly.index, hourly.values, color="#0288d1")
    ax.set_xlabel("Hour of day"); ax.set_ylabel("Patient count (all days)")
    ax.set_title("Arrival Pattern by Hour (all OPD days in arrival_log)")
    ax.set_xticks(range(0, 24))
    plt.tight_layout()
    fig.savefig(FIGS / "07_arrival_pattern.png", dpi=120)
    plt.close(fig)


def fig_complaint_length(merged):
    lengths = merged["chief_complaint"].str.len()
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.hist(lengths.clip(upper=400), bins=60, color="#7b1fa2", edgecolor="white")
    ax.set_xlabel("Character length"); ax.set_ylabel("Count")
    ax.set_title("Chief Complaint Length Distribution")
    plt.tight_layout()
    fig.savefig(FIGS / "08_complaint_length.png", dpi=120)
    plt.close(fig)
    return lengths.describe()


# ── Language / script detection ───────────────────────────────────────────────
def detect_script(text: str) -> str:
    """Very lightweight: checks unicode block of majority characters."""
    if not isinstance(text, str):
        return "unknown"
    devanagari = sum(1 for c in text if "\u0900" <= c <= "\u097F")
    bengali     = sum(1 for c in text if "\u0980" <= c <= "\u09FF")
    telugu      = sum(1 for c in text if "\u0C00" <= c <= "\u0C7F")
    tamil       = sum(1 for c in text if "\u0B80" <= c <= "\u0BFF")
    latin       = sum(1 for c in text if c.isascii() and c.isalpha())
    scores = {"Devanagari": devanagari, "Bengali": bengali,
              "Telugu": telugu, "Tamil": tamil, "Latin/Romanised": latin}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "other/mixed"


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    banner("HC-01 EDA REPORT")

    train, labels, merged, test, alog = load_data()
    vitals_clean = clean_vitals_for_eda(merged)

    # ── 1. Triage distribution ────────────────────────────────────────────────
    section("1. Triage Level Distribution")
    vc = fig_triage_distribution(merged)
    for lvl, cnt in vc.items():
        p(f"  Level {lvl}: {cnt:>6}  ({cnt/len(merged)*100:.1f}%)")
    n_emerg = merged["true_emergency"].sum()
    p(f"\n  true_emergency=1: {n_emerg}  ({n_emerg/len(merged)*100:.1f}%)")
    n_abs = int((merged["assessable"] == 0).sum())
    p(f"  assessable=0  : {n_abs}  ({n_abs/len(merged)*100:.1f}%)")

    # ── 2. Department ─────────────────────────────────────────────────────────
    section("2. Department Distribution")
    vc_dept = fig_department_distribution(merged)
    for dept, cnt in vc_dept.items():
        p(f"  {dept:<40} {cnt:>5}  ({cnt/len(merged)*100:.1f}%)")

    # ── 3. Red flags ──────────────────────────────────────────────────────────
    section("3. Red-Flag Frequency")
    rf_counts = fig_red_flag_frequency(labels)
    n_with = int((labels["red_flags"].str.strip() != "").sum())
    p(f"  Visits with ≥1 flag: {n_with}  ({n_with/len(labels)*100:.1f}%)")
    n_zero = len(rf_counts) - sum(1 for v in rf_counts.values() if v > 0)
    for code, cnt in sorted(rf_counts.items(), key=lambda x: -x[1]):
        p(f"  {code:<40} {cnt:>5}  ({cnt/len(labels)*100:.2f}%)")

    # ── 4. Vital signs ────────────────────────────────────────────────────────
    section("4. Vital Sign Summary (cleaned)")
    fig_vital_distributions(vitals_clean)
    miss = fig_missing_vitals(merged)
    for col, pct in miss.items():
        p(f"  {col:<20} missing: {pct:.1f}%")

    p()
    for col in ["sbp","dbp","hr","temp","spo2","age"]:
        vals = vitals_clean[col].dropna()
        if len(vals):
            p(f"  {col:<6}  n={len(vals):>7}  "
              f"min={vals.min():.1f}  p5={vals.quantile(.05):.1f}  "
              f"median={vals.median():.1f}  p95={vals.quantile(.95):.1f}  "
              f"max={vals.max():.1f}")

    # Vital plausibility issues BEFORE cleaning
    section("4b. Raw vital plausibility issues")
    for col, lo, hi, label in [
        ("bp_systolic",  50, 260, "BP Systolic"),
        ("bp_diastolic", 20, 160, "BP Diastolic"),
        ("pulse_bpm",    25, 250, "Pulse"),
        ("temp_c",       30,  45, "Temp (°C) after F→C"),
        ("spo2_pct",     50, 100, "SpO2"),
    ]:
        raw = pd.to_numeric(merged[col], errors="coerce")
        # °F detection for temp
        if col == "temp_c":
            converted = raw.where(~((raw >= 86) & (raw <= 113)),
                                   (raw - 32) * 5 / 9)
            n_out = int(((converted < lo) | (converted > hi)).sum())
        else:
            n_out = int(((raw.notna()) & ((raw < lo) | (raw > hi))).sum())
        n_zero_bp = int((raw == 0).sum()) if "bp" in col else 0
        p(f"  {label:<20} out-of-range={n_out}"
          + (f"  zero-entries={n_zero_bp}" if n_zero_bp else ""))

    # ── 5. Emergency vs vital distributions ───────────────────────────────────
    section("5. Emergency vs Non-emergency vital means (cleaned)")
    fig_level_by_emergency(merged)
    vc_clean = vitals_clean.copy()
    vc_clean["true_emergency"] = merged["true_emergency"].values
    for col in ["sbp","dbp","hr","temp","spo2"]:
        gp = vc_clean.groupby("true_emergency")[col].mean()
        p(f"  {col:<6}  non-emerg={gp.get(0, float('nan')):.1f}  "
          f"emergency={gp.get(1, float('nan')):.1f}")

    # ── 6. Chief complaint text ───────────────────────────────────────────────
    section("6. Chief Complaint Analysis")
    cl = fig_complaint_length(merged)
    p(f"  Length stats:\n{cl.to_string()}")

    # Script detection on 2000-row sample
    sample_cc = merged["chief_complaint"].sample(min(2000, len(merged)),
                                                   random_state=42)
    scripts = Counter(sample_cc.map(detect_script))
    p("\n  Script distribution (2000-row sample):")
    for sc, cnt in scripts.most_common():
        p(f"    {sc:<25} {cnt:>5}  ({cnt/len(sample_cc)*100:.1f}%)")

    # Uninformative complaints (potential ABSTAIN candidates)
    UNINF = {"", "-", "--", ".", "?", "??", "na", "nan", "opd", "same",
             "check", "xx", "...."}
    uninf_mask = merged["chief_complaint"].str.strip().str.lower().isin(UNINF)
    n_uninf = int(uninf_mask.sum())
    p(f"\n  Uninformative complaints (exact match): {n_uninf}  "
      f"({n_uninf/len(merged)*100:.1f}%)")
    p(f"  assessable=0 cases: {n_abs}  overlap: "
      f"{int((uninf_mask & (merged['assessable']==0)).sum())}")

    # ── 7. Arrival pattern ────────────────────────────────────────────────────
    section("7. Arrival Pattern (arrival_log)")
    fig_arrival_pattern(alog)
    daily = alog.groupby("opd_date").size()
    p(f"  Patients/day: min={daily.min()}  median={int(daily.median())}  "
      f"mean={daily.mean():.0f}  max={daily.max()}")
    consult = pd.to_numeric(alog["consult_minutes"], errors="coerce").dropna()
    p(f"  Consult mins: min={consult.min():.1f}  "
      f"median={consult.median():.1f}  max={consult.max():.1f}")

    # ── 8. Time-based split quality ───────────────────────────────────────────
    section("8. Time-based Train/Val Split Quality Check")
    merged_sorted = merged.sort_values("arrival_ts")
    n = len(merged_sorted)
    cut = int(n * 0.80)
    train_split = merged_sorted.iloc[:cut]
    val_split   = merged_sorted.iloc[cut:]
    p(f"  Train: {len(train_split)}  Val: {len(val_split)}")
    for split_name, split_df in [("Train", train_split), ("Val", val_split)]:
        vc_s = split_df["triage_level"].value_counts().sort_index()
        p(f"  {split_name} level dist: " +
          "  ".join(f"L{l}={c}" for l, c in vc_s.items()))
        em = split_df["true_emergency"].mean()
        p(f"  {split_name} emergency rate: {em:.3f}")

    # ── 9. Feature implications ───────────────────────────────────────────────
    section("9. Key Feature Engineering Implications")
    p("  [age]       age_months / 12 when available, else age_years")
    p("  [vitals]    clip + °F→°C + swap inverted BP + missingness flags")
    p("  [text]      char n-gram TF-IDF (handles multilingual transliteration)")
    p("  [pregnant]  binary flag (Y=1, else 0)")
    p("  [age_band]  infant(<3m), child(<12), adult — impacts vital thresholds")
    p("  [n_usable]  count of non-null cleaned vitals (drives ABSTAIN rule)")

    # ── Save ──────────────────────────────────────────────────────────────────
    out_path = Path(__file__).parent / "eda_summary.txt"
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))

    banner(f"EDA COMPLETE — {len(list(FIGS.glob('*.png')))} figures saved to {FIGS}")
    p(f"  Summary saved to: {out_path}")


if __name__ == "__main__":
    main()
