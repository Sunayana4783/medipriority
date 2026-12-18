"""
evaluate_models.py
==================
Evaluates our model against the baseline on the validation split.

Steps:
  1. Time-based 80/20 split (same as training)
  2. Run our predict pipeline on val set
  3. Run baseline.py logic on val set
  4. Run official evaluate.py scorer on both
  5. Print side-by-side comparison
  6. Save report to models/evaluation_report.json

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.evaluate_models
"""
from __future__ import annotations

import sys
from pathlib import Path
_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

import json
import numpy as np
import pandas as pd
import joblib

from preprocessing.feature_engineering import make_train_val_split
from ml.predict import predict_batch, _load_models

ROOT    = Path(__file__).resolve().parents[2]
DATA    = ROOT / "data"
MODELS  = ROOT / "FULL_CODE" / "models"
EVAL_PY = ROOT / "evaluate.py"
BASE_PY = ROOT / "baseline" / "baseline.py"

# ── Import the official scorer directly (avoid subprocess) ───────────────────
import importlib.util

def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod  = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_official_scorer(sub_df: pd.DataFrame, truth_df: pd.DataFrame) -> dict:
    """Run the official evaluate.py scorer and return the results dict."""
    evaluator = _load_module(EVAL_PY, "evaluator")
    # Write to temp files (evaluator reads from CSV paths)
    import tempfile, os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                     delete=False, encoding="utf-8") as f:
        sub_df.to_csv(f, index=False)
        sub_path = f.name
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv",
                                     delete=False, encoding="utf-8") as f:
        truth_df.to_csv(f, index=False)
        truth_path = f.name
    try:
        sub   = evaluator.load_submission(sub_path)
        truth = evaluator.load_truth(truth_path)
        res   = evaluator.score(sub, truth)
    finally:
        os.unlink(sub_path)
        os.unlink(truth_path)
    return res


def run_baseline(df: pd.DataFrame) -> pd.DataFrame:
    """Run the organizer's baseline.py on a DataFrame."""
    baseline = _load_module(BASE_PY, "baseline")
    # Baseline expects numeric columns as float-convertible;
    # replace empty strings with NaN so astype(float) works
    df2 = df.copy()
    numeric_cols = ["bp_systolic","bp_diastolic","pulse_bpm","temp_c","spo2_pct",
                    "age_years","age_months"]
    for col in numeric_cols:
        if col in df2.columns:
            df2[col] = pd.to_numeric(df2[col].replace("", float("nan")), errors="coerce")
    return baseline.predict(df2)


def print_comparison(our_res: dict, base_res: dict):
    bar = "=" * 70
    print(bar)
    print(f"  {'METRIC':<40} {'OURS':>10} {'BASELINE':>10} {'DELTA':>10}")
    print(bar)
    metrics = [
        ("primary_score",                "Primary Score"),
        ("normalised_safety_score",      "Safety Score"),
        ("emergency_recall",             "Emergency Recall"),
        ("department_accuracy",          "Department Accuracy"),
        ("red_flag_micro_f1",            "Red-Flag Micro F1"),
        ("exact_level_accuracy_non_abstained", "Level Accuracy"),
        ("n_missed_emergencies",         "Missed Emergencies"),
        ("n_abstain",                    "Abstain Count"),
        ("team_cost",                    "Team Cost"),
        ("reference_cost_all_level4",    "Reference Cost"),
    ]
    for key, label in metrics:
        our_v  = our_res.get(key,  "N/A")
        base_v = base_res.get(key, "N/A")
        if isinstance(our_v, float) and isinstance(base_v, float):
            delta = our_v - base_v
            delta_str = f"{delta:+.4f}"
            print(f"  {label:<40} {our_v:>10.4f} {base_v:>10.4f} {delta_str:>10}")
        elif isinstance(our_v, int) and isinstance(base_v, int):
            delta = our_v - base_v
            print(f"  {label:<40} {our_v:>10d} {base_v:>10d} {delta:>+10d}")
        else:
            print(f"  {label:<40} {str(our_v):>10} {str(base_v):>10}")
    print(bar)


def main():
    print("=" * 70)
    print("  HC-01 MODEL EVALUATION")
    print("=" * 70)

    # ── Load data and split ───────────────────────────────────────────────────
    train  = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")

    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)
    print(f"  Val set: {len(df_val)} rows")
    print(f"  Val emergencies: {lbl_val['true_emergency'].astype(int).sum()}")

    # ── Our model predictions ─────────────────────────────────────────────────
    print("\n  Running our model on validation set...")
    models = _load_models()
    our_pred = predict_batch(df_val, models)

    # ── Baseline predictions ──────────────────────────────────────────────────
    print("  Running baseline on validation set...")
    # Need to handle dtype: baseline expects numeric columns as convertible strings
    df_val_reset = df_val.reset_index(drop=True)
    base_pred = run_baseline(df_val_reset)

    # ── Score our model ───────────────────────────────────────────────────────
    print("  Scoring our model...")
    our_res = run_official_scorer(our_pred, lbl_val)

    # ── Score baseline ────────────────────────────────────────────────────────
    print("  Scoring baseline...")
    base_res = run_official_scorer(base_pred, lbl_val)

    # ── Print comparison ──────────────────────────────────────────────────────
    print()
    print_comparison(our_res, base_res)

    # ── Missed emergencies analysis ───────────────────────────────────────────
    print("\n  MISSED EMERGENCIES (our model):")
    missed_ids = our_res.get("missed_emergency_examples", [])
    if missed_ids:
        for vid in missed_ids[:10]:
            row = df_val[df_val["visit_id"] == vid]
            if len(row):
                r = row.iloc[0]
                lbl = lbl_val[lbl_val["visit_id"] == vid]
                pred_row = our_pred[our_pred["visit_id"] == vid]
                print(f"    {vid}")
                print(f"      complaint : {str(r['chief_complaint'])[:80]}")
                print(f"      vitals    : BP={r['bp_systolic']}/{r['bp_diastolic']} "
                      f"HR={r['pulse_bpm']} T={r['temp_c']} SpO2={r['spo2_pct']}")
                if len(lbl):
                    print(f"      true_level: {lbl.iloc[0]['triage_level']}  "
                          f"flags: {lbl.iloc[0]['red_flags']}")
                if len(pred_row):
                    print(f"      predicted : {pred_row.iloc[0]['triage_level']}")
    else:
        print("    None!")

    # ── Cost breakdown ────────────────────────────────────────────────────────
    print("\n  COST BREAKDOWN (our model):")
    cb = our_res.get("cost_breakdown", {})
    for k, v in cb.items():
        print(f"    {k:<40} {v:.1f}")

    # ── Over-triage analysis ──────────────────────────────────────────────────
    print(f"\n  Over-triage cases (predicted too high priority): {our_res.get('n_over_triage', 'N/A')}")
    print(f"  Under-triage non-emergency: {our_res.get('n_under_triage_non_emergency', 'N/A')}")

    # ── Save report ───────────────────────────────────────────────────────────
    report = {
        "our_model": our_res,
        "baseline":  base_res,
        "delta_primary_score": our_res["primary_score"] - base_res["primary_score"],
    }
    out_path = MODELS / "evaluation_report.json"
    with open(out_path, "w") as f:
        json.dump(report, f, indent=2, default=str)
    print(f"\n  Report saved to {out_path}")

    # Final verdict
    delta = our_res["primary_score"] - base_res["primary_score"]
    if delta > 0:
        print(f"\n  OUR MODEL BEATS BASELINE by {delta:+.4f} on the validation set.")
    else:
        print(f"\n  Baseline outperforms our model by {-delta:.4f} on validation set.")
        print("  Consider re-training or adjusting safety thresholds.")


if __name__ == "__main__":
    main()
