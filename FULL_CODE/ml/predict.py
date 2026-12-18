"""
predict.py
==========
Unified prediction pipeline. Combines safety engine + all four ML models
into a single callable that produces one submission row per patient.

DECISION ORDER (strict):
  1. Safety checks (vital plausibility + cleaning)
  2. If safety engine forces Level 1 or 2 -> use that level, dept = Emergency/Casualty
  3. Else if ABSTAIN rule fires -> output ABSTAIN
  4. Else run assessability model -> if predicts non-assessable -> ABSTAIN
  5. Else run triage model -> get predicted level
  6. If any red-flag keyword detected and level > 2 -> escalate to Level 2 (primer rule)
  7. Run department model (only for level 3-5)
  8. Detect red flags via keyword rules (more reliable than ML for rare flags)

SAFETY CONTRACT: ML predictions can NEVER downgrade a safety-forced level.

Run from teamID_H1/FULL_CODE:
    py -3 -m ml.predict --input ../data/intake_test.csv --out ../submission/H1_predictions.csv
"""
from __future__ import annotations

import sys
from pathlib import Path
_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

import argparse
import numpy as np
import pandas as pd
import joblib
import scipy.sparse as sp

from preprocessing.feature_engineering import make_features, load_imputer
from preprocessing.text_preprocessing import load_vectorisers, normalize_text
from safety_engine.safety_checks import run_safety_checks_batch
from ml.train_red_flags import RED_FLAG_CODES, RF_KEYWORDS as _RF_KW_BASE, _make_keyword_features

# ── Extended keyword list (missed-emergency analysis + labor/delivery) ────────
RF_KEYWORDS = dict(_RF_KW_BASE)
RF_KEYWORDS["RF_SUICIDAL"] = RF_KEYWORDS.get("RF_SUICIDAL", []) + [
    "kalai kaat", "khud ko kaat", "haath kaat",
    "apne aap ko", "jaan de du", "jaan dena", "khud ko nuksaan",
]
RF_KEYWORDS["RF_BURNS_MAJOR"] = RF_KEYWORDS.get("RF_BURNS_MAJOR", []) + [
    "jal gay", "jal gayi", "jal gaya", "jal gaye", "aag lag",
]
RF_KEYWORDS["RF_EYE_EMERGENCY"] = RF_KEYWORDS.get("RF_EYE_EMERGENCY", []) + [
    "chuna chala", "aankh mein chuna",
]
RF_KEYWORDS["RF_CHILD_DANGER_SIGNS"] = RF_KEYWORDS.get("RF_CHILD_DANGER_SIGNS", []) + [
    "daura pada", "fits in baby", "bacha behosh",
]
RF_KEYWORDS["RF_DENGUE_WARNING"] = RF_KEYWORDS.get("RF_DENGUE_WARNING", []) + [
    "jo bhi khaye ulti", "ulti band nahi",
]
# Active labor / obstetric emergency: "water broke", "labor pain" etc.
# Maps to RF_PREGNANCY_BLEEDING (closest clinical category for
# active labor/obstetric emergency in the primer's flag set).
RF_KEYWORDS["RF_PREGNANCY_BLEEDING"] = RF_KEYWORDS.get("RF_PREGNANCY_BLEEDING", []) + [
    "labor pain", "labour pain", "water broke", "waters broke",
    "pani toot gaya", "pani toot", "pani nikal raha",
    "prasav peedan", "delivery dard", "baby coming",
    "bacha aa raha", "delivery ho rahi",
    "heavy bleeding after delivery", "after delivery bleeding",
]

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"

EMERGENCY_DEPT  = "Emergency/Casualty"
DEFAULT_DEPT    = "General Medicine"
PAEDIATRIC_DEPT = "Paediatrics"
PAED_AGE_LIMIT  = 12.0
MEDICAL_DEPTS   = {"General Medicine", "Pulmonology/Chest & TB"}


def _load_models():
    """Load all trained model artefacts."""
    word_vec  = joblib.load(MODELS / "word_tfidf.joblib")
    char_vec  = joblib.load(MODELS / "char_tfidf.joblib")
    imputer   = joblib.load(MODELS / "imputer.joblib")

    triage_model  = joblib.load(MODELS / "triage_model.joblib")
    triage_meta   = (joblib.load(MODELS / "triage_model_meta.joblib")
                     if (MODELS / "triage_model_meta.joblib").exists()
                     else {"needs_dense": False})
    dept_model    = joblib.load(MODELS / "department_model.joblib")
    dept_encoder  = joblib.load(MODELS / "department_encoder.joblib")
    rf_model      = joblib.load(MODELS / "red_flag_model.joblib")
    rf_codes      = joblib.load(MODELS / "red_flag_codes_ordered.joblib")
    rf_thresholds = (joblib.load(MODELS / "red_flag_thresholds.joblib")
                     if (MODELS / "red_flag_thresholds.joblib").exists()
                     else [0.5] * 30)
    assess_model  = joblib.load(MODELS / "assessability_model.joblib")

    return {
        "word_vec": word_vec, "char_vec": char_vec, "imputer": imputer,
        "triage": triage_model, "triage_needs_dense": triage_meta["needs_dense"],
        "dept": dept_model, "dept_enc": dept_encoder,
        "rf": rf_model, "rf_codes": rf_codes, "rf_thresholds": rf_thresholds,
        "assess": assess_model,
    }


def _get_age(row: pd.Series) -> float:
    """Return age in fractional years."""
    try:
        age_m = float(row["age_months"]) if row["age_months"] != "" else None
        if age_m is not None and not np.isnan(age_m):
            return age_m / 12.0
        return float(row["age_years"])
    except (ValueError, TypeError):
        return 30.0


def _detect_flags(complaint: str, age: float, temp_raw_str: str) -> list[str]:
    """Keyword red-flag detection + vital-triggered RF_HIGH_FEVER_INFANT."""
    norm_text = normalize_text(complaint)
    flags: set[str] = set()
    for code, kws in RF_KEYWORDS.items():
        if any(kw in norm_text for kw in kws):
            flags.add(code)
    # Vital-triggered: RF_HIGH_FEVER_INFANT
    try:
        temp_raw = float(temp_raw_str) if temp_raw_str != "" else None
    except (ValueError, TypeError):
        temp_raw = None
    if temp_raw is not None and age < 0.25 and temp_raw >= 38.0:
        flags.add("RF_HIGH_FEVER_INFANT")
    return sorted(flags)


def predict_batch(df: pd.DataFrame, models: dict) -> pd.DataFrame:
    """
    Run the full prediction pipeline on a DataFrame of patients.
    Returns a DataFrame with submission columns:
        visit_id, triage_level, department, red_flags, confidence
    """
    word_vec = models["word_vec"]
    char_vec = models["char_vec"]
    imputer  = models["imputer"]

    # 1. Build feature matrix
    X, _ = make_features(df, word_vec, char_vec, imputer=imputer)
    kw_feats = _make_keyword_features(df["chief_complaint"].tolist())
    X_rf = sp.hstack([X, sp.csr_matrix(kw_feats)], format="csr")

    # 2. Safety engine
    safety_decisions = run_safety_checks_batch(df)

    # 3. Batch ML predictions
    X_triage     = X.toarray() if models.get("triage_needs_dense") else X
    triage_pred  = models["triage"].predict(X_triage)
    dept_pred_enc = models["dept"].predict(X)
    dept_pred    = models["dept_enc"].inverse_transform(dept_pred_enc)
    assess_pred  = models["assess"].predict(X)

    try:
        triage_proba = models["triage"].predict_proba(X_triage)
        triage_conf  = triage_proba.max(axis=1)
    except AttributeError:
        triage_proba = None
        triage_conf = np.full(len(df), 0.5)

    rows = []
    for i in range(len(df)):
        visit_id  = df.iloc[i]["visit_id"]
        safety    = safety_decisions[i]
        complaint = str(df.iloc[i]["chief_complaint"])
        age       = _get_age(df.iloc[i])
        temp_str  = str(df.iloc[i]["temp_c"]) if "temp_c" in df.columns else ""

        # --- Level & department decision ---
        if safety.forced_level in (1, 2):
            level      = safety.forced_level
            confidence = 0.95
            department = EMERGENCY_DEPT

        elif safety.should_abstain:
            level      = "ABSTAIN"
            confidence = 0.85
            department = ""

        elif assess_pred[i] == 0 and safety.n_usable_vitals <= 1:
            # ML assessability model says non-assessable AND the primer's vital
            # condition holds (<=1 usable vital). Both conditions are required
            # by primer Section 7, so nurse-recorded vitals un-block assessment
            # after reassessment.
            level      = "ABSTAIN"
            confidence = 0.60
            department = ""

        else:
            level      = int(triage_pred[i])
            confidence = float(triage_conf[i])

            # Low-confidence safety check: if ML predicts Level 1 or 2 but
            # the safety engine did NOT force it (vitals are non-critical),
            # and the model confidence is below 0.40, use the second-best
            # prediction. This prevents the high class weight for emergencies
            # from spuriously assigning Level 1/2 to routine complaints.
            if level <= 2 and confidence < 0.40 and triage_proba is not None:
                proba_row = triage_proba[i]
                # Sort classes by probability descending and pick the
                # highest-probability non-emergency class (3, 4, or 5)
                sorted_idx = proba_row.argsort()[::-1]
                classes = models["triage"].classes_
                for idx in sorted_idx:
                    candidate = int(classes[idx])
                    if candidate >= 3:
                        level = candidate
                        confidence = float(proba_row[idx])
                        break

            if level <= 2:
                department = EMERGENCY_DEPT
            else:
                department = str(dept_pred[i])
                if age < PAED_AGE_LIMIT and department in MEDICAL_DEPTS:
                    department = PAEDIATRIC_DEPT

        # --- Red flag detection (keyword rules) ---
        if isinstance(level, str) and level == "ABSTAIN":
            flags = []
        else:
            flags = _detect_flags(complaint, age, temp_str)

        # --- SAFETY RULE: any detected red flag forces at least Level 2 ---
        # Primer Section 4: "Any red flag makes the patient at least Level 2"
        if flags and isinstance(level, int) and level > 2:
            level      = 2
            department = EMERGENCY_DEPT
            confidence = max(float(confidence), 0.70)

        rows.append({
            "visit_id":     visit_id,
            "triage_level": level,
            "department":   department,
            "red_flags":    ";".join(flags),
            "confidence":   round(float(confidence), 3),
        })

    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description="HC-01 prediction pipeline")
    parser.add_argument("--input",  default="../data/intake_test.csv")
    parser.add_argument("--out",    default="../submission/H1_predictions.csv")
    parser.add_argument("--models", default=None)
    args = parser.parse_args()

    global MODELS
    if args.models:
        MODELS = Path(args.models)

    df = pd.read_csv(Path(args.input), dtype=str,
                     keep_default_na=False, encoding="utf-8")
    print(f"Input: {args.input}  ({len(df)} patients)")

    models = _load_models()
    print("Models loaded. Running predictions...")
    predictions = predict_batch(df, models)

    abstain_count = (predictions["triage_level"] == "ABSTAIN").sum()
    print(f"\n  Prediction summary:")
    print(f"    Total rows     : {len(predictions)}")
    print(f"    ABSTAIN        : {abstain_count}")
    for lvl in [1, 2, 3, 4, 5]:
        n = (predictions["triage_level"] == lvl).sum()
        print(f"    Level {lvl}       : {n}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    predictions.to_csv(out_path, index=False, encoding="utf-8")
    print(f"\n  Saved {len(predictions)} predictions to {out_path}")


if __name__ == "__main__":
    main()
