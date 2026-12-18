"""
Unit tests for preprocessing: vital cleaning, demographics, text handling,
and feature assembly.

Run from teamID_H1/FULL_CODE:
    py -3 -m pytest tests/test_preprocessing.py -q
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from preprocessing.clean_data import clean_vitals, clean_demographics, get_age_and_preg
from preprocessing.text_preprocessing import (
    normalize_text, is_uninformative, build_tfidf_pipeline, transform_text,
    UNINFORMATIVE_EXACT,
)
from preprocessing.feature_engineering import (
    make_features, make_train_val_split,
    NUMERIC_COLS, BOOL_COLS, VITAL_COLS,
)


# ── fixtures / helpers ────────────────────────────────────────────────────────
def _frame(**overrides) -> pd.DataFrame:
    """One intake row with sane defaults; override any CSV column."""
    base = {
        "visit_id": "OPD-T0000001",
        "arrival_ts": "2026-08-03T08:00:00",
        "age_years": "40", "age_months": "",
        "sex": "M", "pregnant": "", "arrival_mode": "walk-in",
        "bp_systolic": "120", "bp_diastolic": "80",
        "pulse_bpm": "80", "temp_c": "37.0", "spo2_pct": "98",
        "chief_complaint": "sir dard hai",
        "known_conditions": "", "current_medications": "",
    }
    base.update(overrides)
    return pd.DataFrame([base])


# ── clean_vitals ─────────────────────────────────────────────────────────────
class TestCleanVitals:
    def test_normal_values_pass_through(self):
        v = clean_vitals(_frame()).iloc[0]
        assert (v["sbp"], v["dbp"], v["hr"], v["temp"], v["spo2"]) == (120, 80, 80, 37.0, 98)
        assert v["n_usable_vitals"] == 4
        assert not any(bool(v[f"{c}_invalid"]) for c in VITAL_COLS)

    def test_bp_zero_means_not_measured(self):
        v = clean_vitals(_frame(bp_systolic="0", bp_diastolic="0")).iloc[0]
        assert bool(v["sbp_missing"]) and bool(v["dbp_missing"])
        assert np.isnan(v["sbp"]) and np.isnan(v["dbp"])
        assert v["n_usable_vitals"] == 3

    def test_inverted_bp_pair_is_swapped(self):
        v = clean_vitals(_frame(bp_systolic="80", bp_diastolic="120")).iloc[0]
        assert v["sbp"] == 120 and v["dbp"] == 80

    def test_out_of_range_pulse_invalidated(self):
        v = clean_vitals(_frame(pulse_bpm="1544")).iloc[0]
        assert bool(v["hr_invalid"]) and np.isnan(v["hr"])
        assert v["n_usable_vitals"] == 3

    def test_fahrenheit_temperature_converted(self):
        v = clean_vitals(_frame(temp_c="100.4")).iloc[0]   # 100.4°F
        assert v["temp"] == pytest.approx(38.0, abs=0.01)

    def test_impossible_celsius_invalidated(self):
        v = clean_vitals(_frame(temp_c="3.6")).iloc[0]
        assert bool(v["temp_invalid"]) and np.isnan(v["temp"])

    def test_spo2_999_invalidated(self):
        v = clean_vitals(_frame(spo2_pct="999")).iloc[0]
        assert bool(v["spo2_invalid"]) and np.isnan(v["spo2"])

    def test_missing_vitals_counted(self):
        v = clean_vitals(
            _frame(bp_systolic="", pulse_bpm="", temp_c="", spo2_pct="")
        ).iloc[0]
        assert v["n_usable_vitals"] == 0

    def test_partial_vitals_partial_count(self):
        v = clean_vitals(
            _frame(bp_systolic="", pulse_bpm="", temp_c="", spo2_pct="97")
        ).iloc[0]
        assert v["n_usable_vitals"] == 1


# ── clean_demographics ───────────────────────────────────────────────────────
class TestCleanDemographics:
    def test_age_months_takes_precedence_for_infants(self):
        # 14 months ≈ 1.17y -> child band (NOT infant: primer infant is <3mo)
        d = clean_demographics(_frame(age_years="1", age_months="14")).iloc[0]
        assert d["age"] == pytest.approx(14 / 12, abs=1e-9)
        assert d["age_band"] == "child_lt12"
        # 2 months ≈ 0.17y -> infant band
        d2 = clean_demographics(_frame(age_years="0", age_months="2")).iloc[0]
        assert d2["age"] == pytest.approx(2 / 12, abs=1e-9)
        assert d2["age_band"] == "infant_lt3m"

    def test_age_bands(self):
        assert clean_demographics(_frame(age_years="5")).iloc[0]["age_band"] == "child_lt12"
        assert clean_demographics(_frame(age_years="30")).iloc[0]["age_band"] == "adult"

    def test_pregnant_and_arrival_flags(self):
        d = clean_demographics(
            _frame(sex="F", pregnant="Y", arrival_mode="ambulance-referred")
        ).iloc[0]
        assert d["pregnant"] == 1 and d["sex_F"] == 1
        assert d["arrival_ambulance"] == 1

    def test_get_age_and_preg_raw_string(self):
        age, preg = get_age_and_preg(_frame(pregnant="unknown"))
        assert float(age.iloc[0]) == pytest.approx(40.0)
        # The helper upper-cases pregnancy for "Y"/"N" matching downstream.
        assert preg.iloc[0] == "UNKNOWN"
        age2, preg2 = get_age_and_preg(_frame(pregnant="y"))
        assert preg2.iloc[0] == "Y"


# ── text preprocessing ──────────────────────────────────────────────────────
class TestTextPreprocessing:
    def test_normalize_preserves_devanagari(self):
        assert "डॉक्टर" in normalize_text("डॉक्टर साहब मुझे सफ़ेद दाग हैं")

    def test_normalize_collapses_whitespace_and_lowercases_ascii(self):
        assert normalize_text("  Chest   PAIN ") == "chest pain"

    def test_uninformative_exact_set(self):
        for token in ("", "-", "?", "opd", "nan"):
            assert is_uninformative(token) or token == ""
        assert is_uninformative("-")
        assert is_uninformative("OPD".lower())

    def test_informative_text_not_flagged(self):
        assert not is_uninformative("sir dard hai")

    def test_tfidf_roundtrip_shape_and_transform(self):
        # Shared tokens keep word vocabulary non-empty under min_df=2.
        corpus = ["chest pain since morning dard",
                  "kamar dard 2 weeks dard",
                  "डॉक्टर साहब बुखार dard",
                  "fever and rash with dard"]
        word_vec, char_vec, X = build_tfidf_pipeline(corpus, max_word=50, max_char=100)
        assert X.shape[0] == 4
        assert len(word_vec.vocabulary_) > 0 and len(char_vec.vocabulary_) > 0
        assert X.shape[1] == len(word_vec.vocabulary_) + len(char_vec.vocabulary_)
        X2 = transform_text(corpus[:2], word_vec, char_vec)
        assert X2.shape == (2, X.shape[1])


# ── feature engineering ─────────────────────────────────────────────────────
class TestFeatureEngineering:
    def test_make_features_shape_and_no_nan(self):
        df = pd.concat([_frame(), _frame(visit_id="OPD-T0000002",
                                         chief_complaint="bukhar hai")], ignore_index=True)
        corpus = df["chief_complaint"].tolist()
        word_vec, char_vec, _ = build_tfidf_pipeline(corpus, max_word=50, max_char=100)
        X, imputer = make_features(df, word_vec, char_vec, fit_imputer=True)
        dense_head = X[:, : len(NUMERIC_COLS) + len(BOOL_COLS)].toarray()
        assert not np.isnan(dense_head).any()
        assert X.shape[0] == 2
        assert X.shape[1] == len(NUMERIC_COLS) + len(BOOL_COLS) + \
            len(word_vec.vocabulary_) + len(char_vec.vocabulary_)
        # Reuse the fitted imputer on new rows
        X2, _ = make_features(df, word_vec, char_vec, imputer=imputer)
        assert X2.shape == X.shape

    def test_time_split_is_chronological_and_label_aligned(self):
        df = pd.DataFrame({
            "visit_id": [f"OPD-T{i:07d}" for i in range(10)],
            "arrival_ts": [f"2026-08-{d:02d}T08:00:00" for d in range(3, 13)],
            "age_years": ["30"] * 10, "age_months": [""] * 10,
            "sex": ["M"] * 10, "pregnant": [""] * 10,
            "arrival_mode": ["walk-in"] * 10,
            "bp_systolic": ["120"] * 10, "bp_diastolic": ["80"] * 10,
            "pulse_bpm": ["80"] * 10, "temp_c": ["37"] * 10, "spo2_pct": ["98"] * 10,
            "chief_complaint": ["x"] * 10,
            "known_conditions": [""] * 10, "current_medications": [""] * 10,
        })
        labels = pd.DataFrame({
            "visit_id": df["visit_id"],
            "triage_level": ["4"] * 8 + ["2", "1"],
            "department": ["General Medicine"] * 8 + ["Emergency/Casualty"] * 2,
            "true_emergency": ["0"] * 8 + ["1", "1"],
            "red_flags": [""] * 10,
            "assessable": ["1"] * 10,
        })
        tr_df, val_df, tr_lbl, val_lbl = make_train_val_split(df, labels, val_fraction=0.2)
        assert len(tr_df) == 8 and len(val_df) == 2
        # Validation must be the LATEST timestamps (rows 8 and 9 of 0..9)
        assert set(val_df["visit_id"]) == {"OPD-T0000008", "OPD-T0000009"}
        # Labels follow their visits across the split (no shuffling leakage)
        assert set(val_lbl["visit_id"]) == set(val_df["visit_id"])
        assert (val_lbl["true_emergency"] == "1").all()
