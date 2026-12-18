"""
train_assessability.py
======================
Trains the assessability classifier (binary: 0=cannot assess, 1=can assess).

assessable=0 cases (1.9% of training data) are the patients where
ABSTAIN is the correct answer. The rule-based abstain.py handles the
cleanest cases; this model learns the softer boundary.

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.train_assessability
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
from sklearn.metrics import (classification_report, f1_score,
                              precision_score, recall_score)

from preprocessing.feature_engineering import (
    make_features, make_train_val_split, load_imputer,
)
from preprocessing.text_preprocessing import load_vectorisers

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"


def main():
    print("=" * 60)
    print("  TRAINING ASSESSABILITY CLASSIFIER")
    print("=" * 60)

    train  = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")

    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)
    print(f"  Train: {len(df_tr)}  Val: {len(df_val)}")
    print(f"  assessable=0 in train: {(lbl_tr['assessable']=='0').sum()}")
    print(f"  assessable=0 in val  : {(lbl_val['assessable']=='0').sum()}")

    word_vec, char_vec = load_vectorisers(MODELS)
    imputer            = load_imputer(MODELS)

    print("  Building features...")
    X_tr,  _ = make_features(df_tr,  word_vec, char_vec, imputer=imputer)
    X_val, _ = make_features(df_val, word_vec, char_vec, imputer=imputer)

    y_tr  = lbl_tr["assessable"].astype(int).values
    y_val = lbl_val["assessable"].astype(int).values

    models_to_try = {
        "LogisticRegression": LogisticRegression(
            C=1.0, max_iter=500, class_weight="balanced",
            solver="saga", n_jobs=-1, random_state=42,
        ),
        "RandomForest": RandomForestClassifier(
            n_estimators=200, max_depth=10, min_samples_leaf=5,
            class_weight="balanced", n_jobs=-1, random_state=42,
        ),
    }

    best_name  = None
    best_f1    = -1
    best_model = None
    results    = {}

    for name, clf in models_to_try.items():
        print(f"\n  Training {name}...")
        clf.fit(X_tr, y_tr)
        y_pred = clf.predict(X_val)
        # We care most about recall on assessable=0 (catching cases we should ABSTAIN on)
        # But also precision (avoid abstaining on assessable patients)
        f1_0 = f1_score(y_val, y_pred, pos_label=0, zero_division=0)
        rec_0 = recall_score(y_val, y_pred, pos_label=0, zero_division=0)
        pre_0 = precision_score(y_val, y_pred, pos_label=0, zero_division=0)
        print(f"    assessable=0: F1={f1_0:.4f}  P={pre_0:.4f}  R={rec_0:.4f}")
        results[name] = {"f1_non_assessable": f1_0}
        if f1_0 > best_f1:
            best_f1    = f1_0
            best_name  = name
            best_model = clf

    print(f"\n  Best model: {best_name}  (F1 on non-assessable={best_f1:.4f})")
    y_pred_best = best_model.predict(X_val)
    print("\n  Classification report:")
    print(classification_report(y_val, y_pred_best,
                                 target_names=["non-assessable","assessable"],
                                 zero_division=0))

    joblib.dump(best_model, MODELS / "assessability_model.joblib")
    with open(MODELS / "assessability_results.json", "w") as f:
        json.dump({"best_model": best_name, "results": results}, f, indent=2)
    print("  Saved assessability_model.joblib")


if __name__ == "__main__":
    main()
