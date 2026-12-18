"""
train_triage.py
===============
Trains the triage-level classifier (5-class: levels 1-5).

IMPORTANT design choices:
- Class weights are heavily skewed toward Level 1/2 to penalise missed emergencies.
  The scoring function penalises a missed emergency 20x more than over-triage.
- We compare Logistic Regression, Random Forest, and HistGradientBoosting.
- The final model is chosen by a custom safety score on the validation set, NOT accuracy.
- Safety engine decisions (forced L1/L2 or ABSTAIN) are applied AFTER the model
  predicts — the model only runs on rows where safety returned None.

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.train_triage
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
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report
from sklearn.utils.class_weight import compute_class_weight

from preprocessing.feature_engineering import (
    make_features, make_train_val_split,
    save_imputer, load_imputer, NUMERIC_COLS, BOOL_COLS,
)
from preprocessing.text_preprocessing import load_vectorisers, fit_and_save
from safety_engine.safety_checks import run_safety_checks_batch

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"

# ── Custom safety-aware score ──────────────────────────────────────────────────
COST_MISSED_EMERGENCY = 20.0
COST_UNDER_PER_LEVEL  = 2.0
COST_OVER_PER_LEVEL   = 1.0
COST_OVER_CAP         = 4.0
REFERENCE_LEVEL       = 4

def _case_cost(t: int, p: int, emerg: int) -> float:
    if emerg == 1:
        return 0.0 if p <= 2 else COST_MISSED_EMERGENCY
    if p > t:
        return COST_UNDER_PER_LEVEL * (p - t)
    if p < t:
        return min(COST_OVER_PER_LEVEL * (t - p), COST_OVER_CAP)
    return 0.0

def safety_score(y_true: np.ndarray, y_pred: np.ndarray,
                 true_emergency: np.ndarray) -> float:
    """
    Normalised safety score component: 1 - (team_cost / ref_cost).
    Higher is better; range approximately [-inf, 1].
    """
    costs = np.array([_case_cost(t, p, e)
                      for t, p, e in zip(y_true, y_pred, true_emergency)])
    ref   = np.array([_case_cost(t, REFERENCE_LEVEL, e)
                      for t, e in zip(y_true, true_emergency)])
    team_c, ref_c = costs.sum(), ref.sum()
    if ref_c == 0:
        return 0.0
    return float(np.clip(1 - team_c / ref_c, -1, 1))


def emergency_recall(y_pred: np.ndarray, true_emergency: np.ndarray) -> float:
    em_mask = true_emergency == 1
    if em_mask.sum() == 0:
        return 1.0
    caught = y_pred[em_mask] <= 2
    return float(caught.mean())


# ── Build class weights biased toward emergencies ─────────────────────────────
def _make_class_weights(y: np.ndarray) -> dict[int, float]:
    """
    Compute balanced class weights, then apply an extra multiplier to
    classes 1 and 2 to reflect the 20x missed-emergency penalty.

    Emergency-weight tuning:
      Level 1 (89 train rows, 0.4%): 10x extra — extremely rare, catastrophic to miss
      Level 2 (620 train rows, 3.6%): 2x extra — still important but model must
                                       not assign L2 to every uncertain case
    The previous 5x multiplier for both levels caused the model to over-predict
    Level 2 for mild/routine complaints (observed as near-universal L2 output).
    """
    classes = np.array([1, 2, 3, 4, 5])
    present = np.unique(y)
    base_weights = compute_class_weight("balanced", classes=present, y=y)
    weight_dict  = dict(zip(present.tolist(), base_weights.tolist()))
    # Extra penalty boost: aggressive only for Level 1
    if 1 in weight_dict:
        weight_dict[1] *= 10.0
    if 2 in weight_dict:
        weight_dict[2] *= 3.0
    # Fill any missing classes
    for c in classes:
        if c not in weight_dict:
            weight_dict[c] = 1.0
    return weight_dict


def main():
    print("=" * 60)
    print("  TRAINING TRIAGE-LEVEL CLASSIFIER")
    print("=" * 60)

    # ── Load data ─────────────────────────────────────────────────────────────
    train = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                        keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")

    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)
    print(f"  Train: {len(df_tr)}  Val: {len(df_val)}")

    # ── TF-IDF vectorisers — fit on TRAINING PARTITION ONLY (no leakage) ──────
    if not (MODELS / "word_tfidf.joblib").exists():
        print("  Fitting TF-IDF vectorisers on training partition only...")
        fit_and_save(df_tr["chief_complaint"].tolist(), MODELS)
    word_vec, char_vec = load_vectorisers(MODELS)

    # ── Build feature matrices ────────────────────────────────────────────────
    print("  Building features...")
    X_tr,  imputer = make_features(df_tr,  word_vec, char_vec, fit_imputer=True)
    X_val, _       = make_features(df_val, word_vec, char_vec, imputer=imputer)
    save_imputer(imputer, MODELS)

    y_tr  = lbl_tr["triage_level"].astype(int).values
    y_val = lbl_val["triage_level"].astype(int).values
    em_tr  = lbl_tr["true_emergency"].astype(int).values
    em_val = lbl_val["true_emergency"].astype(int).values

    # ── Run safety checks on val set to understand overlap ───────────────────
    print("  Running safety checks on validation set...")
    safety_val = run_safety_checks_batch(df_val)
    safety_forced_val = np.array([
        d.forced_level if d.forced_level is not None else 0
        for d in safety_val
    ])
    # Rows where safety engine has no opinion → let model decide
    ml_mask_val = safety_forced_val == 0

    # ── Train models ──────────────────────────────────────────────────────────
    class_weights = _make_class_weights(y_tr)
    print(f"  Class weights: {class_weights}")

    models_to_try = {
        "LogisticRegression": LogisticRegression(
            C=0.1,
            max_iter=2000,
            class_weight=class_weights,
            solver="saga",
            n_jobs=-1,
            random_state=42,
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=300,
            max_depth=25,
            min_samples_leaf=3,
            class_weight=class_weights,
            n_jobs=-1,
            random_state=42,
        ),
    }

    best_name  = None
    best_score = -999
    best_model = None
    results    = {}

    for name, clf in models_to_try.items():
        print(f"\n  Training {name}...")
        clf.fit(X_tr, y_tr)
        y_pred_val = clf.predict(X_val)

        # Merge safety decisions into predictions
        y_final = y_pred_val.copy()
        for i, d in enumerate(safety_val):
            if d.should_abstain:
                y_final[i] = 0   # 0 = ABSTAIN in evaluator
            elif d.forced_level is not None:
                y_final[i] = d.forced_level

        ss  = safety_score(y_val, y_final, em_val)
        er  = emergency_recall(y_final, em_val)
        acc = float((y_pred_val[ml_mask_val] == y_val[ml_mask_val]).mean())
        composite = 0.6 * ss + 0.2 * er

        print(f"    safety_score   = {ss:.4f}")
        print(f"    emerg_recall   = {er:.4f}")
        print(f"    exact_acc(ml)  = {acc:.4f}")
        print(f"    composite      = {composite:.4f}")

        results[name] = {"safety_score": ss, "emergency_recall": er,
                         "exact_accuracy": acc, "composite": composite}

        if composite > best_score:
            best_score = composite
            best_name  = name
            best_model = clf

    print(f"\n  Best model: {best_name}  (composite={best_score:.4f})")

    # ── Save best model ───────────────────────────────────────────────────────
    out_path = MODELS / "triage_model.joblib"
    joblib.dump(best_model, out_path)
    joblib.dump({"name": best_name, "needs_dense": False},
                MODELS / "triage_model_meta.joblib")
    print(f"  Saved: {out_path}")

    # Save results
    results_path = MODELS / "triage_results.json"
    with open(results_path, "w") as f:
        json.dump({"best_model": best_name, "results": results}, f, indent=2)
    print(f"  Saved: {results_path}")

    # Classification report for best model
    y_pred_best = best_model.predict(X_val)
    print("\n  Classification report (val, ML predictions only):")
    print(classification_report(y_val, y_pred_best, labels=[1,2,3,4,5],
                                 zero_division=0))


if __name__ == "__main__":
    main()
