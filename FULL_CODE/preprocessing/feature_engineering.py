"""
feature_engineering.py
=======================
Assembles the final feature matrix used by all four ML models.

NOTE: When running as a script, run from teamID_H1/FULL_CODE:
    py -3 -m preprocessing.feature_engineering

Feature groups (order preserved):
  G1 — Cleaned numeric vitals:   sbp, dbp, hr, temp, spo2  (5 cols)
  G2 — Missingness flags:        *_missing for each vital   (5 cols)
  G3 — Plausibility flags:       *_invalid for each vital   (5 cols)
  G4 — Usable vital count:       n_usable_vitals             (1 col)
  G5 — Demographic numeric:      age, pregnant,
                                 sex_F, sex_M, sex_Other,
                                 arrival_ambulance, arrival_family (7 cols)
  G6 — TF-IDF text features:     word + char n-grams (sparse, 15,000 cols)

Total dense columns: 23  +  TF-IDF sparse block

The design keeps vitals and demographics dense and text sparse so that
tree-based models (which ignore sparsity structure) and linear models
(which benefit from sparse multiplication) both work efficiently.

Public API
----------
make_features(df, word_vec, char_vec, imputer=None, fit_imputer=False)
    -> scipy.sparse.csr_matrix

    df          : intake DataFrame (raw, any size)
    word_vec    : fitted TfidfVectorizer
    char_vec    : fitted TfidfVectorizer
    imputer     : fitted SimpleImputer for dense vitals (or None → median)
    fit_imputer : if True, fit the imputer on this df (use on training data only)

    Returns a sparse matrix where rows correspond to df rows.

make_train_val_split(df, labels, val_fraction=0.20)
    -> (df_train, df_val, labels_train, labels_val)
    Time-based split: earliest val_fraction rows go to validation.

NUMERIC_COLS  — list of dense column names (for reference by other modules)
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

import joblib
import numpy as np
import pandas as pd
import scipy.sparse as sp
from sklearn.impute import SimpleImputer
from sklearn.feature_extraction.text import TfidfVectorizer

from preprocessing.clean_data import clean_vitals, clean_demographics
from preprocessing.text_preprocessing import transform_text, normalize_text

# ── Column groups ─────────────────────────────────────────────────────────────
VITAL_COLS     = ["sbp", "dbp", "hr", "temp", "spo2"]
MISSING_COLS   = [f"{v}_missing" for v in VITAL_COLS]
INVALID_COLS   = [f"{v}_invalid" for v in VITAL_COLS]
USABLE_COL     = ["n_usable_vitals"]
DEMO_COLS      = ["age", "pregnant", "sex_F", "sex_M", "sex_Other",
                  "arrival_ambulance", "arrival_family"]

NUMERIC_COLS   = VITAL_COLS + USABLE_COL + DEMO_COLS   # cols that need imputation
BOOL_COLS      = MISSING_COLS + INVALID_COLS            # already 0/1, no imputation


def _build_dense(df: pd.DataFrame) -> pd.DataFrame:
    """Return the dense numeric + flag block (no imputation yet)."""
    v = clean_vitals(df)
    d = clean_demographics(df)
    dense = pd.concat([v, d], axis=1)
    return dense


def make_features(
    df: pd.DataFrame,
    word_vec: TfidfVectorizer,
    char_vec: TfidfVectorizer,
    imputer: Optional[SimpleImputer] = None,
    fit_imputer: bool = False,
) -> tuple[sp.csr_matrix, Optional[SimpleImputer]]:
    """
    Build the full feature matrix for a batch of patients.

    Returns
    -------
    X        : sparse (n_rows × n_features) csr_matrix
    imputer  : fitted SimpleImputer (same object if passed in, new if fit_imputer=True)
    """
    dense = _build_dense(df)

    # Separate numeric columns (need imputation) from boolean flags (no imputation)
    num_block  = dense[NUMERIC_COLS].astype(float)
    bool_block = dense[BOOL_COLS].astype(float)

    # Impute missing numerics with median (safe: median is never a critical value)
    if fit_imputer:
        imputer = SimpleImputer(strategy="median")
        num_imputed = imputer.fit_transform(num_block)
    elif imputer is not None:
        num_imputed = imputer.transform(num_block)
    else:
        # Fallback: simple column-median imputation without fitting
        num_imputed = num_block.fillna(num_block.median()).values

    # Boolean flags: fill remaining NaN with 0
    bool_arr = bool_block.fillna(0).values

    # Combine dense blocks into a sparse matrix
    dense_arr = np.hstack([num_imputed, bool_arr])
    X_dense   = sp.csr_matrix(dense_arr)

    # Text features
    texts  = df["chief_complaint"].fillna("").tolist()
    X_text = transform_text(texts, word_vec, char_vec)

    # Stack
    X = sp.hstack([X_dense, X_text], format="csr")
    return X, imputer


def make_train_val_split(
    df: pd.DataFrame,
    labels: pd.DataFrame,
    val_fraction: float = 0.20,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """
    Time-based train/validation split.
    Sorts by arrival_ts, takes the last val_fraction rows as validation.
    Returns (df_train, df_val, labels_train, labels_val).
    """
    df = df.copy()
    df["_ts"] = pd.to_datetime(df["arrival_ts"], errors="coerce")
    df_sorted = df.sort_values("_ts").drop(columns=["_ts"])
    idx_sorted = df_sorted.index

    cut = int(len(df_sorted) * (1 - val_fraction))
    train_idx = idx_sorted[:cut]
    val_idx   = idx_sorted[cut:]

    df_train = df_sorted.loc[train_idx]
    df_val   = df_sorted.loc[val_idx]

    # Align labels by visit_id
    labels_indexed = labels.set_index("visit_id")
    labels_train = labels_indexed.loc[df_train["visit_id"].values].reset_index()
    labels_val   = labels_indexed.loc[df_val["visit_id"].values].reset_index()

    return df_train, df_val, labels_train, labels_val


def save_imputer(imputer: SimpleImputer, model_dir: Union[str, Path]) -> None:
    Path(model_dir).mkdir(parents=True, exist_ok=True)
    joblib.dump(imputer, Path(model_dir) / "imputer.joblib")


def load_imputer(model_dir: Union[str, Path]) -> SimpleImputer:
    return joblib.load(Path(model_dir) / "imputer.joblib")


# ── Self-test ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    from pathlib import Path
    # Allow running directly: add FULL_CODE to path
    _FC = Path(__file__).resolve().parents[1]
    if str(_FC) not in sys.path:
        sys.path.insert(0, str(_FC))

    import pandas as pd
    from preprocessing.text_preprocessing import load_vectorisers, fit_and_save

    root   = Path(__file__).resolve().parents[2]
    models = root / "FULL_CODE" / "models"

    train  = pd.read_csv(root / "data" / "intake_train.csv",
                         dtype=str, keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(root / "data" / "train_labels.csv",
                         dtype=str, keep_default_na=False, encoding="utf-8")

    # Fit vectorisers if not already saved
    if not (models / "word_tfidf.joblib").exists():
        print("Fitting TF-IDF vectorisers on training partition only...")
        fit_and_save(tr_df["chief_complaint"].tolist(), models)

    word_vec, char_vec = load_vectorisers(models)

    # Time-based split
    df_tr, df_val, lbl_tr, lbl_val = make_train_val_split(train, labels)
    print(f"Train: {len(df_tr)}  Val: {len(df_val)}")

    # Build features for training set, fitting imputer
    print("Building training features...")
    X_tr, imputer = make_features(df_tr, word_vec, char_vec, fit_imputer=True)
    print(f"  X_train shape : {X_tr.shape}")
    print(f"  NaN in dense  : {np.isnan(X_tr[:, :len(NUMERIC_COLS)].toarray()).sum()}")

    # Build features for val set using same imputer
    print("Building validation features...")
    X_val, _ = make_features(df_val, word_vec, char_vec, imputer=imputer)
    print(f"  X_val shape   : {X_val.shape}")

    # Save imputer
    save_imputer(imputer, models)
    print(f"  Imputer saved to {models}/imputer.joblib")

    # Verify no shape mismatch
    assert X_tr.shape[1] == X_val.shape[1], "Feature count mismatch!"

    print()
    print("Feature column breakdown:")
    print(f"  Numeric vitals   : {len(VITAL_COLS)}")
    print(f"  Usable vital cnt : {len(USABLE_COL)}")
    print(f"  Demographics     : {len(DEMO_COLS)}")
    print(f"  Missing flags    : {len(MISSING_COLS)}")
    print(f"  Invalid flags    : {len(INVALID_COLS)}")
    text_cols = X_tr.shape[1] - len(NUMERIC_COLS) - len(BOOL_COLS)
    print(f"  TF-IDF text      : {text_cols}")
    print(f"  TOTAL            : {X_tr.shape[1]}")

    print()
    print("All feature_engineering tests passed.")
