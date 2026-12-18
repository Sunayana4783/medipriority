"""
train_red_flags.py
==================
Trains the multi-label red-flag classifier (30 binary targets).

Approach: One Logistic Regression classifier per flag (OneVsRest pattern).
Red flags are very rare (0.03%-0.61% each). Class weighting is essential.

The baseline keyword rules are incorporated as additional binary features
to give the model a strong starting point, letting it learn corrections
and additional patterns from the full feature set.

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.train_red_flags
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
from sklearn.multioutput import MultiOutputClassifier
from sklearn.metrics import f1_score, precision_score, recall_score
import scipy.sparse as sp

from preprocessing.feature_engineering import (
    make_features, make_train_val_split, load_imputer,
)
from preprocessing.text_preprocessing import load_vectorisers, normalize_text

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"

# Full list of 30 red-flag codes (matches evaluate.py)
RED_FLAG_CODES = [
    "RF_CHEST_PAIN_CARDIAC", "RF_STROKE_SIGNS", "RF_RESP_DISTRESS",
    "RF_ALTERED_SENSORIUM", "RF_SEIZURE", "RF_SEVERE_BLEEDING",
    "RF_PREGNANCY_BLEEDING", "RF_ECLAMPSIA_SIGNS", "RF_REDUCED_FETAL_MOVEMENT",
    "RF_POISONING", "RF_SNAKEBITE", "RF_SCORPION_STING",
    "RF_SEVERE_DEHYDRATION", "RF_HIGH_FEVER_INFANT", "RF_CHILD_DANGER_SIGNS",
    "RF_SEPSIS_SIGNS", "RF_MENINGITIS_SIGNS", "RF_DENGUE_WARNING",
    "RF_SUICIDAL", "RF_ACUTE_PSYCHOSIS_AGITATION", "RF_TRAUMA_MAJOR",
    "RF_ANAPHYLAXIS", "RF_DKA_SIGNS", "RF_HYPOGLYCAEMIA",
    "RF_HEAT_STROKE", "RF_ACUTE_ABDOMEN", "RF_THUNDERCLAP_HEADACHE",
    "RF_TESTICULAR_TORSION", "RF_EYE_EMERGENCY", "RF_BURNS_MAJOR",
]

# Keyword rules from baseline.py for feature augmentation
RF_KEYWORDS = {
    "RF_CHEST_PAIN_CARDIAC": ["chest pain", "chest mein dard", "seene mein dard",
                               "chhati mein dard", "chest heaviness", "pressure in chest",
                               "buke byatha", "nenju vali", "chaati noppi", "heavy feeling",
                               "ghabrahat", "dil mein dard"],
    "RF_STROKE_SIGNS": ["face deviated", "mouth tilted", "muh tedha", "munh tedha",
                        "slurred", "zubaan", "paralysis", "one side", "ek side",
                        "ek taraf ka haath"],
    "RF_RESP_DISTRESS": ["cannot breathe", "gasping", "saans nahi le", "saans bilkul",
                         "saans ukhad", "pasli chal", "chest indrawing", "choking"],
    "RF_ALTERED_SENSORIUM": ["unconscious", "not responding", "behosh", "hosh nahi",
                              "confused", "pehchaan nahi"],
    "RF_SEIZURE": ["fits", "jhatke", "convuls", "seizure", "mirgi", "daura"],
    "RF_SEVERE_BLEEDING": ["vomiting blood", "blood in vomit", "khoon ki ulti",
                           "black stool", "kaali tatti", "khoon band nahi",
                           "bleeding a lot", "lot of blood"],
    "RF_PREGNANCY_BLEEDING": ["bleeding in pregnancy", "pregnancy mein bleeding",
                               "garbh mein khoon", "after delivery"],
    "RF_ECLAMPSIA_SIGNS": ["severe headache", "blurred vision", "fits in pregnancy",
                            "face swelling pregnancy", "eclampsia"],
    "RF_REDUCED_FETAL_MOVEMENT": ["baby movement", "fetal movement", "bachcha hilna",
                                   "baby nahi hila", "reduced movement"],
    "RF_POISONING": ["poison", "pesticide", "insecticide", "zeher", "keede maarne",
                     "kerosene", "mitti ka tel", "goliyan kha", "overdose"],
    "RF_SNAKEBITE": ["snake", "saanp", "saap", "paamu", "paambu", "shaap"],
    "RF_SCORPION_STING": ["scorpion", "bichhu", "bichhoo", "vinchu"],
    "RF_SEVERE_DEHYDRATION": ["sunken eyes", "not drinking", "not feeding",
                               "bahut kam peshab", "dehydration severe",
                               "unable to drink"],
    "RF_HIGH_FEVER_INFANT": [],   # handled by vital rules
    "RF_CHILD_DANGER_SIGNS": ["unable to drink", "vomiting everything",
                               "lethargic", "convulsions in child",
                               "not breastfeed", "not feeding", "bahut kamzor"],
    "RF_SEPSIS_SIGNS": ["cold limbs", "clammy skin", "thanda haath",
                        "bahut kam peshab", "fever confusion"],
    "RF_MENINGITIS_SIGNS": ["neck stiffness", "gardan akad", "gardan nahi jhuka"],
    "RF_DENGUE_WARNING": ["dengue", "abdominal pain fever", "bleeding gums fever",
                          "black stools fever", "dengue warning"],
    "RF_SUICIDAL": ["suicide", "end life", "ending life", "marne ka", "marne ke",
                    "khud ko"],
    "RF_ACUTE_PSYCHOSIS_AGITATION": ["agitated", "violent", "aggressive",
                                      "pagal ho gaya", "maarne laga"],
    "RF_TRAUMA_MAJOR": ["accident", "fell from roof", "fell from tree",
                        "chhat se gir", "ped se gir", "road accident",
                        "truck", "head injury blackout"],
    "RF_ANAPHYLAXIS": ["lips and face swollen", "hont aur", "throat closing",
                       "gala band", "allergic reaction swelling"],
    "RF_DKA_SIGNS": ["diabetic vomiting", "dka", "sugar very high vomiting",
                     "deep breathing diabetic"],
    "RF_HYPOGLYCAEMIA": ["sugar low", "sugar gir gayi", "sweating shaking diabetic",
                         "hypoglycaemia", "shakiness diabetic"],
    "RF_HEAT_STROKE": ["heat stroke", "heat exposure confusion", "bahut garm collapse"],
    "RF_ACUTE_ABDOMEN": ["severe abdominal pain hard", "distended belly",
                         "no stool gas", "hernia stuck", "one sided pain missed period"],
    "RF_THUNDERCLAP_HEADACHE": ["worst headache", "sar phat", "thunderclap"],
    "RF_TESTICULAR_TORSION": ["testicular pain sudden", "anda mein dard"],
    "RF_EYE_EMERGENCY": ["chuna", "chemical in eye", "acid in eye", "tezaab aankh",
                         "sudden vision loss"],
    "RF_BURNS_MAJOR": ["burnt", "burns", "jal gay", "face burns"],
}


def _make_keyword_features(texts: list[str]) -> np.ndarray:
    """Binary matrix: n_samples x n_flags, 1 if any keyword present."""
    n = len(texts)
    k = len(RED_FLAG_CODES)
    out = np.zeros((n, k), dtype=np.float32)
    normed = [normalize_text(t) for t in texts]
    for j, code in enumerate(RED_FLAG_CODES):
        kws = RF_KEYWORDS.get(code, [])
        if not kws:
            continue
        for i, text in enumerate(normed):
            if any(kw in text for kw in kws):
                out[i, j] = 1.0
    return out


def _parse_flags(raw: str) -> list[str]:
    if not raw.strip():
        return []
    return [f.strip() for f in raw.replace(",", ";").split(";") if f.strip()]


def _build_label_matrix(label_series: pd.Series) -> np.ndarray:
    n = len(label_series)
    k = len(RED_FLAG_CODES)
    code_to_idx = {c: i for i, c in enumerate(RED_FLAG_CODES)}
    Y = np.zeros((n, k), dtype=np.int8)
    for i, raw in enumerate(label_series):
        for f in _parse_flags(str(raw)):
            if f in code_to_idx:
                Y[i, code_to_idx[f]] = 1
    return Y


def main():
    print("=" * 60)
    print("  TRAINING RED-FLAG CLASSIFIER")
    print("=" * 60)

    train  = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                         keep_default_na=False, encoding="utf-8")

    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)
    print(f"  Train: {len(df_tr)}  Val: {len(df_val)}")

    word_vec, char_vec = load_vectorisers(MODELS)
    imputer            = load_imputer(MODELS)

    print("  Building features...")
    X_tr_base,  _ = make_features(df_tr,  word_vec, char_vec, imputer=imputer)
    X_val_base, _ = make_features(df_val, word_vec, char_vec, imputer=imputer)

    # Add keyword features as extra columns
    kw_tr  = _make_keyword_features(df_tr["chief_complaint"].tolist())
    kw_val = _make_keyword_features(df_val["chief_complaint"].tolist())
    X_tr  = sp.hstack([X_tr_base,  sp.csr_matrix(kw_tr)],  format="csr")
    X_val = sp.hstack([X_val_base, sp.csr_matrix(kw_val)], format="csr")

    Y_tr  = _build_label_matrix(lbl_tr["red_flags"])
    Y_val = _build_label_matrix(lbl_val["red_flags"])

    print(f"  Y_train positives: {Y_tr.sum()}  Y_val positives: {Y_val.sum()}")

    # ── Train multi-output classifier with threshold tuning ──────────────────
    print("  Training MultiOutputClassifier (LogisticRegression)...")
    base_clf = LogisticRegression(
        C=1.0, max_iter=500, class_weight="balanced",
        solver="saga", n_jobs=1, random_state=42,
    )
    clf = MultiOutputClassifier(base_clf, n_jobs=-1)
    clf.fit(X_tr, Y_tr)

    # Find optimal threshold per flag on training set (maximise F1)
    Y_prob_tr = np.column_stack([
        est.predict_proba(X_tr)[:, 1] for est in clf.estimators_
    ])
    thresholds = []
    for j in range(len(RED_FLAG_CODES)):
        best_thresh = 0.5
        best_f1 = 0.0
        for t in np.arange(0.1, 0.95, 0.05):
            y_bin = (Y_prob_tr[:, j] >= t).astype(int)
            f1 = f1_score(Y_tr[:, j], y_bin, zero_division=0)
            if f1 > best_f1:
                best_f1 = f1
                best_thresh = t
        thresholds.append(best_thresh)

    # Apply calibrated thresholds on val set
    Y_prob_val = np.column_stack([
        est.predict_proba(X_val)[:, 1] for est in clf.estimators_
    ])
    Y_pred = np.zeros_like(Y_prob_val, dtype=int)
    for j, t in enumerate(thresholds):
        Y_pred[:, j] = (Y_prob_val[:, j] >= t).astype(int)

    micro_f1   = f1_score(Y_val, Y_pred, average="micro",    zero_division=0)
    micro_prec = precision_score(Y_val, Y_pred, average="micro", zero_division=0)
    micro_rec  = recall_score(Y_val, Y_pred, average="micro",  zero_division=0)
    print(f"  (threshold-tuned) Micro F1={micro_f1:.4f}  P={micro_prec:.4f}  R={micro_rec:.4f}")

    print("\n  Per-flag F1 (non-zero only):")
    for j, code in enumerate(RED_FLAG_CODES):
        f1 = f1_score(Y_val[:, j], Y_pred[:, j], zero_division=0)
        n_true = int(Y_val[:, j].sum())
        if n_true > 0 or f1 > 0:
            print(f"    {code:<40} F1={f1:.3f}  n_true={n_true}")

    # ── Save ──────────────────────────────────────────────────────────────────
    joblib.dump(clf,              MODELS / "red_flag_model.joblib")
    joblib.dump(RED_FLAG_CODES,   MODELS / "red_flag_codes_ordered.joblib")
    joblib.dump(thresholds,       MODELS / "red_flag_thresholds.joblib")
    with open(MODELS / "red_flag_results.json", "w") as f:
        json.dump({"micro_f1": micro_f1, "micro_precision": micro_prec,
                   "micro_recall": micro_rec}, f, indent=2)
    print(f"\n  Saved red_flag_model.joblib + red_flag_thresholds.joblib")


if __name__ == "__main__":
    main()
