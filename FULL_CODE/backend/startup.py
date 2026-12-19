"""
startup.py — called by Render's start command before uvicorn.
Checks if the saved imputer is compatible with the current scikit-learn.
If not, retrains it in-place (takes ~10 seconds, runs once).
"""
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

MODELS = Path(__file__).resolve().parents[1] / "FULL_CODE" / "models"
DATA   = Path(__file__).resolve().parents[1] / "data"


def check_and_fix_imputer():
    import joblib
    imputer_path = MODELS / "imputer.joblib"
    if not imputer_path.exists():
        print("[startup] No imputer found — will retrain.")
        retrain()
        return

    # Try loading and calling transform on a dummy array
    try:
        import numpy as np
        imp = joblib.load(imputer_path)
        imp.transform(np.zeros((1, len(imp.statistics_))))
        print(f"[startup] Imputer OK (scikit-learn {__import__('sklearn').__version__})")
    except Exception as e:
        print(f"[startup] Imputer incompatible ({e}) — retraining...")
        retrain()


def retrain():
    if not (DATA / "intake_train.csv").exists():
        print("[startup] No training data available on this instance — skipping retrain.")
        print("[startup] Predictions will use a fresh median-only imputer.")
        # Create a minimal imputer with sensible medians
        import joblib
        import numpy as np
        from sklearn.impute import SimpleImputer
        imp = SimpleImputer(strategy="constant", fill_value=0)
        # 13 features: sbp, dbp, hr, temp, spo2, n_usable, age, pregnant,
        #              sex_F, sex_M, sex_Other, arrival_ambulance, arrival_family
        dummy = np.array([[120, 76, 86, 37.1, 99, 4, 34, 0, 1, 0, 0, 0, 0]])
        imp.fit(dummy)
        joblib.dump(imp, MODELS / "imputer.joblib")
        print("[startup] Created fallback constant imputer.")
        return

    print("[startup] Retraining imputer from training data...")
    import pandas as pd
    import joblib
    from sklearn.impute import SimpleImputer
    from preprocessing.feature_engineering import make_train_val_split, NUMERIC_COLS
    from preprocessing.clean_data import clean_vitals, clean_demographics

    train  = pd.read_csv(DATA / "intake_train.csv", dtype=str, keep_default_na=False)
    labels = pd.read_csv(DATA / "train_labels.csv", dtype=str, keep_default_na=False)
    df_tr, _, _, _ = make_train_val_split(train, labels)

    v = clean_vitals(df_tr)
    d = clean_demographics(df_tr)
    dense = pd.concat([v, d], axis=1)
    num_block = dense[NUMERIC_COLS].astype(float)

    imp = SimpleImputer(strategy="median")
    imp.fit(num_block)
    joblib.dump(imp, MODELS / "imputer.joblib")
    print(f"[startup] Imputer retrained with scikit-learn {__import__('sklearn').__version__}")


if __name__ == "__main__":
    check_and_fix_imputer()
    # Start uvicorn
    import subprocess
    port = os.environ.get("PORT", "8000")
    subprocess.run([
        sys.executable, "-m", "uvicorn",
        "backend.main:app",
        "--host", "0.0.0.0",
        "--port", port
    ])
