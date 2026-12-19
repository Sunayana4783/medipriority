"""
retrain_imputer.py
Retrains and saves the imputer with current scikit-learn version.
Run from FULL_CODE/: py -3 -m ml.retrain_imputer
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pandas as pd
import numpy as np
import joblib
from sklearn.impute import SimpleImputer
from preprocessing.feature_engineering import NUMERIC_COLS, make_train_val_split
from preprocessing.clean_data import clean_vitals, clean_demographics

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = ROOT / "FULL_CODE" / "models"

train  = pd.read_csv(DATA / "intake_train.csv", dtype=str, keep_default_na=False)
labels = pd.read_csv(DATA / "train_labels.csv", dtype=str, keep_default_na=False)
df_tr, df_val, _, _ = make_train_val_split(train, labels)

from preprocessing.clean_data import clean_vitals, clean_demographics
import pandas as pd
import numpy as np

v  = clean_vitals(df_tr)
d  = clean_demographics(df_tr)
from preprocessing.feature_engineering import USABLE_COL, DEMO_COLS, VITAL_COLS
dense = pd.concat([v, d], axis=1)
num_block = dense[NUMERIC_COLS].astype(float)

imputer = SimpleImputer(strategy="median")
imputer.fit(num_block)
joblib.dump(imputer, MODELS / "imputer.joblib")
print(f"Saved imputer with scikit-learn {__import__('sklearn').__version__}")
print(f"n_features: {len(imputer.statistics_)}")
print(f"medians: {[round(float(x),2) for x in imputer.statistics_]}")
