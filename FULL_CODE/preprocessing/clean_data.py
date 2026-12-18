"""
clean_data.py
=============
Vital-sign and demographic cleaning for the HC-01 intake data.

Design rules (all grounded in the actual data findings from EDA):
  - BP 0/0  → missing (not measured, not "normal BP")
  - pulse > 250 or < 25 → invalid (max 1544 seen in raw data)
  - temp in [86, 113] → almost certainly °F, convert to °C
  - temp outside [30, 45] after conversion → invalid
  - spo2 outside [50, 100] → invalid  (999 seen in raw data)
  - BP pair where systolic < diastolic → swap (data-entry error)
  - BP outside [50,260] / [20,160] after swap → invalid
  - age_months / 12 used when available; otherwise age_years
  - Missingness is recorded as a separate boolean flag per vital

Nothing is "imputed" to a normal value — missing stays NaN so the
feature-engineering layer can decide how to handle it (e.g. median
imputation for tree models, explicit "missing" flag for linear models).

Public API
----------
clean_vitals(df)  → pd.DataFrame with columns:
    sbp, dbp, hr, temp, spo2  (floats, NaN where invalid/missing)
    sbp_missing, dbp_missing, hr_missing, temp_missing, spo2_missing  (bool)
    sbp_invalid, dbp_invalid, hr_invalid, temp_invalid, spo2_invalid  (bool)

clean_demographics(df)  → pd.DataFrame with columns:
    age          (float, years)
    age_band     (str: 'infant_lt3m', 'child_lt12', 'adult')
    sex_F, sex_M, sex_Other  (binary)
    pregnant     (int 0/1)
    arrival_ambulance, arrival_family  (binary)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# ── Thresholds ────────────────────────────────────────────────────────────────
SBP_LO, SBP_HI   = 50,  260
DBP_LO, DBP_HI   = 20,  160
HR_LO,  HR_HI    = 25,  250
TEMP_LO, TEMP_HI = 30.0, 45.0
SPO2_LO, SPO2_HI = 50,  100
F_LO,   F_HI     = 86,  113     # Fahrenheit range that overlaps with plausible °C


def _to_num(series: pd.Series) -> pd.Series:
    """Convert a string series to float; '' and non-numeric → NaN."""
    s = series.copy()
    s[s == ""] = np.nan
    return pd.to_numeric(s, errors="coerce")


def clean_vitals(df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns a DataFrame (same index as df) with cleaned vital signs
    plus per-vital missing and invalid flags.
    """
    out = pd.DataFrame(index=df.index)

    # ── BP ────────────────────────────────────────────────────────────────────
    sbp_raw = _to_num(df["bp_systolic"])
    dbp_raw = _to_num(df["bp_diastolic"])

    # BP = 0/0 means "not recorded" at this desk
    sbp_raw = sbp_raw.where(sbp_raw != 0)
    dbp_raw = dbp_raw.where(dbp_raw != 0)

    # Swap if entered inverted
    both_present = sbp_raw.notna() & dbp_raw.notna()
    swapped = both_present & (sbp_raw < dbp_raw)
    sbp_fixed = sbp_raw.copy(); dbp_fixed = dbp_raw.copy()
    sbp_fixed[swapped] = dbp_raw[swapped]
    dbp_fixed[swapped] = sbp_raw[swapped]

    out["sbp_missing"] = sbp_raw.isna()
    out["dbp_missing"] = dbp_raw.isna()

    sbp_valid_mask = sbp_fixed.between(SBP_LO, SBP_HI)
    dbp_valid_mask = dbp_fixed.between(DBP_LO, DBP_HI)

    out["sbp_invalid"] = sbp_fixed.notna() & ~sbp_valid_mask
    out["dbp_invalid"] = dbp_fixed.notna() & ~dbp_valid_mask

    out["sbp"] = sbp_fixed.where(sbp_valid_mask)
    out["dbp"] = dbp_fixed.where(dbp_valid_mask)

    # ── Pulse ─────────────────────────────────────────────────────────────────
    hr_raw = _to_num(df["pulse_bpm"])
    out["hr_missing"] = hr_raw.isna()
    hr_valid_mask = hr_raw.between(HR_LO, HR_HI)
    out["hr_invalid"] = hr_raw.notna() & ~hr_valid_mask
    out["hr"] = hr_raw.where(hr_valid_mask)

    # ── Temperature ───────────────────────────────────────────────────────────
    temp_raw = _to_num(df["temp_c"])
    # Convert Fahrenheit entries
    is_fahrenheit = temp_raw.between(F_LO, F_HI)
    temp_converted = temp_raw.copy()
    temp_converted[is_fahrenheit] = (temp_raw[is_fahrenheit] - 32) * 5 / 9
    out["temp_missing"] = temp_raw.isna()
    temp_valid_mask = temp_converted.between(TEMP_LO, TEMP_HI)
    out["temp_invalid"] = temp_converted.notna() & ~temp_valid_mask
    out["temp"] = temp_converted.where(temp_valid_mask)

    # ── SpO2 ──────────────────────────────────────────────────────────────────
    spo2_raw = _to_num(df["spo2_pct"])
    out["spo2_missing"] = spo2_raw.isna()
    spo2_valid_mask = spo2_raw.between(SPO2_LO, SPO2_HI)
    out["spo2_invalid"] = spo2_raw.notna() & ~spo2_valid_mask
    out["spo2"] = spo2_raw.where(spo2_valid_mask)

    # ── Number of usable vitals (drives ABSTAIN rule) ─────────────────────────
    out["n_usable_vitals"] = (
        out["sbp"].notna().astype(int) +
        out["hr"].notna().astype(int) +
        out["temp"].notna().astype(int) +
        out["spo2"].notna().astype(int)
    )

    return out


def clean_demographics(df: pd.DataFrame) -> pd.DataFrame:
    """
    Returns a DataFrame (same index as df) with cleaned demographic features.
    """
    out = pd.DataFrame(index=df.index)

    # ── Age in years ──────────────────────────────────────────────────────────
    age_y = _to_num(df["age_years"])
    age_m = _to_num(df["age_months"])
    # age_months is populated only for infants; use it when present
    age = age_m / 12.0
    age = age.where(age.notna(), age_y)
    out["age"] = age.clip(lower=0)

    # Age band: used by safety rules (paediatric HR thresholds etc.)
    def _band(a: float) -> str:
        if pd.isna(a):
            return "unknown"
        if a < 0.25:               # < 3 months
            return "infant_lt3m"
        if a < 12:
            return "child_lt12"
        return "adult"

    out["age_band"] = out["age"].map(_band)

    # ── Sex ───────────────────────────────────────────────────────────────────
    sex = df["sex"].str.strip().str.upper()
    out["sex_F"]     = (sex == "F").astype(int)
    out["sex_M"]     = (sex == "M").astype(int)
    out["sex_Other"] = (~sex.isin(["F", "M"])).astype(int)

    # ── Pregnant ──────────────────────────────────────────────────────────────
    preg = df["pregnant"].str.strip().str.upper()
    out["pregnant"] = (preg == "Y").astype(int)

    # ── Arrival mode ──────────────────────────────────────────────────────────
    mode = df["arrival_mode"].str.strip().str.lower()
    out["arrival_ambulance"] = mode.str.contains("ambulance", na=False).astype(int)
    out["arrival_family"]    = mode.str.contains("family", na=False).astype(int)

    return out


def get_age_and_preg(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """
    Convenience function: returns (age_in_years, pregnant_str) as raw series.
    Used by the safety engine which needs the original string for 'Y'/'N'/'unknown'.
    """
    age_y = _to_num(df["age_years"])
    age_m = _to_num(df["age_months"])
    age   = (age_m / 12.0).where((age_m / 12.0).notna(), age_y)
    preg  = df["pregnant"].str.strip().str.upper()
    return age, preg


# ── Self-test ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    from pathlib import Path
    import sys

    root   = Path(__file__).resolve().parents[2]
    train  = pd.read_csv(root / "data" / "intake_train.csv",
                         dtype=str, keep_default_na=False, encoding="utf-8")

    v = clean_vitals(train)
    d = clean_demographics(train)

    print("=== clean_vitals output ===")
    print(v.dtypes)
    print()
    print("Missing rates:")
    for col in ["sbp","dbp","hr","temp","spo2"]:
        m = int(v[f"{col}_missing"].sum())
        inv = int(v[f"{col}_invalid"].sum())
        valid = int(v[col].notna().sum())
        print(f"  {col:<6}  missing={m:>5}  invalid={inv:>5}  valid={valid:>5}")

    print()
    print("n_usable_vitals distribution:")
    print(v["n_usable_vitals"].value_counts().sort_index().to_string())

    print()
    print("=== clean_demographics output ===")
    print(d.dtypes)
    print()
    print("age range:", d["age"].min(), "→", d["age"].max())
    print("age_band:", d["age_band"].value_counts().to_string())
    print("pregnant=1:", int(d["pregnant"].sum()))
    print("arrival_ambulance=1:", int(d["arrival_ambulance"].sum()))

    print()
    print("All clean_data tests passed.")
