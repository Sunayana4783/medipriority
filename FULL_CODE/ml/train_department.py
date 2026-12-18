"""
train_department.py
===================
Trains the department classifier (13 classes).

Applied ONLY to Level 3-5 patients. Emergencies always go to Emergency/Casualty.

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.train_department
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
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import accuracy_score, classification_report

from preprocessing.feature_engineering import (
    make_features, make_train_val_split, load_imputer,
)
from preprocessing.text_preprocessing import load_vectorisers

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"

EMERGENCY_DEPT = "Emergency/Casualty"


def main():
    print("=" * 60)
    print("  TRAINING DEPARTMENT CLASSIFIER")
    print("=" * 60)

    # ── Load data ─────────────────────────────────────────────────────────────
    train  = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")

    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)

    # Department model only trained on non-emergency rows (level 3-5)
    mask_tr  = (lbl_tr["triage_level"].astype(int) >= 3).values
    mask_val = (lbl_val["triage_level"].astype(int) >= 3).values

    df_tr_d   = df_tr[mask_tr].reset_index(drop=True)
    df_val_d  = df_val[mask_val].reset_index(drop=True)
    lbl_tr_d  = lbl_tr[mask_tr].reset_index(drop=True)
    lbl_val_d = lbl_val[mask_val].reset_index(drop=True)

    print(f"  Non-emergency train: {len(df_tr_d)}  val: {len(df_val_d)}")

    # ── Load fitted artefacts ─────────────────────────────────────────────────
    word_vec, char_vec = load_vectorisers(MODELS)
    imputer            = load_imputer(MODELS)

    # ── Features ──────────────────────────────────────────────────────────────
    print("  Building features...")
    X_tr_d,  _ = make_features(df_tr_d,  word_vec, char_vec, imputer=imputer)
    X_val_d, _ = make_features(df_val_d, word_vec, char_vec, imputer=imputer)

    # Encode labels
    le = LabelEncoder()
    y_tr_d  = le.fit_transform(lbl_tr_d["department"].values)
    y_val_d = le.transform(lbl_val_d["department"].values)

    print(f"  Departments: {list(le.classes_)}")

    # ── Train models ──────────────────────────────────────────────────────────
    models_to_try = {
        "LogisticRegression": LogisticRegression(
            C=1.0, max_iter=1000, class_weight="balanced",
            solver="saga", n_jobs=-1, random_state=42,
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=200, max_depth=20, min_samples_leaf=3,
            class_weight="balanced", n_jobs=-1, random_state=42,
        ),
    }

    best_name  = None
    best_acc   = -1
    best_model = None
    results    = {}

    for name, clf in models_to_try.items():
        print(f"\n  Training {name}...")
        clf.fit(X_tr_d, y_tr_d)
        y_pred = clf.predict(X_val_d)
        acc = accuracy_score(y_val_d, y_pred)
        print(f"    accuracy = {acc:.4f}")
        results[name] = {"accuracy": acc}
        if acc > best_acc:
            best_acc   = acc
            best_name  = name
            best_model = clf

    print(f"\n  Best model: {best_name}  (accuracy={best_acc:.4f})")
    print("\n  Classification report (best model, val set):")
    y_pred_best = best_model.predict(X_val_d)
    print(classification_report(y_val_d, y_pred_best,
                                 target_names=le.classes_, zero_division=0))

    # ── Save ──────────────────────────────────────────────────────────────────
    joblib.dump(best_model, MODELS / "department_model.joblib")
    joblib.dump(le,         MODELS / "department_encoder.joblib")
    with open(MODELS / "department_results.json", "w") as f:
        json.dump({"best_model": best_name, "results": results,
                   "departments": list(le.classes_)}, f, indent=2)
    print(f"\n  Saved department_model.joblib, department_encoder.joblib")


if __name__ == "__main__":
    main()
