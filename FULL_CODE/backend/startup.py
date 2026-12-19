"""
startup.py — called by Render's start command before uvicorn.
Checks if the saved imputer is compatible with current scikit-learn.
If not, creates a fresh one with correct medians (no training data needed).
"""
import sys
import os
from pathlib import Path

# FULL_CODE/ directory
FC = Path(__file__).resolve().parent.parent   # FULL_CODE/
MODELS = FC / "models"
MODELS.mkdir(parents=True, exist_ok=True)


def fix_imputer():
    import numpy as np
    import joblib
    from sklearn.impute import SimpleImputer

    imp_path = MODELS / "imputer.joblib"

    # Try loading existing imputer
    if imp_path.exists():
        try:
            imp = joblib.load(imp_path)
            # Test it works with current sklearn
            imp.transform(np.zeros((1, len(imp.statistics_))))
            print(f"[startup] Imputer OK (sklearn {__import__('sklearn').__version__})")
            return
        except Exception as e:
            print(f"[startup] Imputer incompatible: {e}")
            print("[startup] Creating fresh imputer with known medians...")

    # Create fresh imputer with the medians computed during training
    # Order: sbp, dbp, hr, temp, spo2, n_usable, age,
    #        pregnant, sex_F, sex_M, sex_Other, arrival_ambulance, arrival_family
    known_medians = [120.0, 76.0, 86.0, 37.1, 99.0, 4.0, 34.0,
                     0.0,   1.0,  0.0,  0.0,  0.0,  0.0]

    imp = SimpleImputer(strategy="constant", fill_value=0)
    dummy = np.array([known_medians])
    imp.fit(dummy)
    # Override fill_value with actual medians
    imp.statistics_ = np.array(known_medians)
    joblib.dump(imp, imp_path)
    print(f"[startup] Created fresh imputer with known medians (sklearn {__import__('sklearn').__version__})")


def fix_tfidf():
    """If TF-IDF vectorisers are missing, create minimal placeholders."""
    import joblib
    from sklearn.feature_extraction.text import TfidfVectorizer

    for name in ["word_tfidf.joblib", "char_tfidf.joblib"]:
        path = MODELS / name
        if not path.exists():
            print(f"[startup] {name} missing — creating placeholder...")
            if "word" in name:
                vec = TfidfVectorizer(analyzer="word", ngram_range=(1,2),
                                      max_features=5000, min_df=1, sublinear_tf=True,
                                      token_pattern=r"(?u)\b\S+\b")
            else:
                vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2,5),
                                      max_features=10000, min_df=1, sublinear_tf=True)
            vec.fit(["fever", "chest pain", "headache", "cough", "diabetes",
                     "bukhar", "dard", "seene mein", "saans", "pet mein"])
            joblib.dump(vec, path)
            print(f"[startup] Created placeholder {name}")
        else:
            print(f"[startup] {name} OK")


if __name__ == "__main__":
    sys.path.insert(0, str(FC))

    print(f"[startup] FULL_CODE path: {FC}")
    print(f"[startup] Models path: {MODELS}")

    fix_imputer()
    fix_tfidf()

    # Start uvicorn
    import subprocess
    port = os.environ.get("PORT", "8000")
    print(f"[startup] Starting uvicorn on port {port}")
    result = subprocess.run([
        sys.executable, "-m", "uvicorn",
        "backend.main:app",
        "--host", "0.0.0.0",
        "--port", port
    ], cwd=str(FC))
    sys.exit(result.returncode)
