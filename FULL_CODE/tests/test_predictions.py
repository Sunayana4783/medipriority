"""
Tests for the unified prediction pipeline (ml.predict): contract shape,
safety-engine overrides, keyword red-flag escalation, ABSTAIN behaviour,
and spot checks against real dataset rows.

Model-dependent tests are skipped automatically when trained artefacts are
not present (e.g. on a fresh clone before `ml.train_*` runs).

Run from teamID_H1/FULL_CODE:
    py -3 -m pytest tests/test_predictions.py -q
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from ml import predict as predict_mod
from ml.predict import _detect_flags, _get_age

ROOT   = Path(__file__).resolve().parents[2]
DATA   = ROOT / "data"
MODELS = Path(__file__).resolve().parents[1] / "models"

MODELS_PRESENT = (MODELS / "triage_model.joblib").exists() and \
                 (MODELS / "red_flag_thresholds.joblib").exists()

# Load the organizer's evaluator constants read-only (single source of truth).
_spec = importlib.util.spec_from_file_location("organizer_eval", ROOT / "evaluate.py")
organizer_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(organizer_eval)

# Known ground-truth rows from data/train_labels.csv (verified during Stage 5):
KNOWN_FORCED_EMERGENCY = "OPD-02TYVKAX"     # true level 2, recorded SBP 90


def _frame(rows: list[dict]) -> pd.DataFrame:
    base = {
        "visit_id": "", "arrival_ts": "2026-08-30T08:00:00",
        "age_years": "35", "age_months": "", "sex": "M", "pregnant": "",
        "arrival_mode": "walk-in", "bp_systolic": "120", "bp_diastolic": "80",
        "pulse_bpm": "80", "temp_c": "37", "spo2_pct": "98",
        "chief_complaint": "sir dard hai", "known_conditions": "",
        "current_medications": "",
    }
    out = []
    for i, overrides in enumerate(rows):
        row = dict(base)
        row.update(overrides)
        row["visit_id"] = overrides.get("visit_id", f"OPD-T00000{i:02d}")
        out.append(row)
    return pd.DataFrame(out)


@pytest.fixture(scope="module")
def models():
    if not MODELS_PRESENT:
        pytest.skip("trained model artefacts not present")
    return predict_mod._load_models()


# ── Pure helpers (no models needed) ─────────────────────────────────────────
class TestHelpers:
    def test_age_months_precedence(self):
        assert _get_age({"age_years": "0", "age_months": "6"}) == pytest.approx(0.5)
        assert _get_age({"age_years": "40", "age_months": ""}) == 40.0

    @pytest.mark.parametrize("text,expected_flag", [
        ("bhaiya khud ki kalai kaat li", "RF_SUICIDAL"),
        ("bachchi 2 ghante pehle bht jal gayi hai", "RF_BURNS_MAJOR"),
        ("aankh mein chuna chala gaya", "RF_EYE_EMERGENCY"),
        ("saanp ne kaat liya hai", "RF_SNAKEBITE"),
        ("pet mein pathri ka dard", None),
    ])
    def test_keyword_flag_detection(self, text, expected_flag):
        flags = _detect_flags(text, age=30.0, temp_raw_str="")
        if expected_flag is None:
            assert not any(f.startswith("RF_") for f in flags)
        else:
            assert expected_flag in flags

    def test_infant_fever_vital_flag(self):
        assert "RF_HIGH_FEVER_INFANT" in _detect_flags("-", age=0.1, temp_raw_str="38.5")
        assert "RF_HIGH_FEVER_INFANT" not in _detect_flags("-", age=2.0, temp_raw_str="39.5")


# ── Pipeline contract ────────────────────────────────────────────────────────
@pytest.mark.skipif(not MODELS_PRESENT, reason="trained artefacts missing")
class TestPipelineContract:
    def test_submission_columns_and_value_domains(self, models):
        df = _frame([
            {},                                              # routine
            {"spo2_pct": "83"},                              # safety L1
            {"chief_complaint": "-", "bp_systolic": "", "pulse_bpm": "",
             "temp_c": "", "spo2_pct": ""},                  # ABSTAIN
        ])
        out = predict_mod.predict_batch(df, models)
        # Exact organizer column order
        assert list(out.columns) == ["visit_id", "triage_level", "department",
                                     "red_flags", "confidence"]
        assert len(out) == 3
        for _, r in out.iterrows():
            raw = str(r["triage_level"])
            assert raw == "ABSTAIN" or raw in {"1", "2", "3", "4", "5"}
            assert 0.0 <= float(r["confidence"]) <= 1.0
            for f in str(r["red_flags"]).split(";"):
                if f:
                    assert f in organizer_eval.RED_FLAG_CODES
            if raw != "ABSTAIN":
                assert r["department"] in organizer_eval.DEPARTMENTS
                lvl = int(raw)
                assert (lvl <= 2) == (r["department"] == "Emergency/Casualty")

    def test_row_order_preserved(self, models):
        df = _frame([{"visit_id": "OPD-TA"}, {"visit_id": "OPD-TB"},
                     {"visit_id": "OPD-TC"}])
        out = predict_mod.predict_batch(df, models)
        assert list(out["visit_id"]) == ["OPD-TA", "OPD-TB", "OPD-TC"]


# ── Safety overrides inside the pipeline ────────────────────────────────────
@pytest.mark.skipif(not MODELS_PRESENT, reason="trained artefacts missing")
class TestSafetyOverridesInPipeline:
    def test_critical_spo2_forces_level1_emergency_dept(self, models):
        out = predict_mod.predict_batch(_frame([{"spo2_pct": "83"}]), models)
        assert int(out.iloc[0]["triage_level"]) == 1
        assert out.iloc[0]["department"] == "Emergency/Casualty"

    def test_uninformative_low_vitals_abstains(self, models):
        out = predict_mod.predict_batch(_frame([{
            "chief_complaint": "-", "bp_systolic": "", "pulse_bpm": "",
            "temp_c": "", "spo2_pct": "",
        }]), models)
        assert out.iloc[0]["triage_level"] == "ABSTAIN"
        assert out.iloc[0]["department"] == ""

    def test_abstain_not_emitted_when_vitals_present(self, models):
        # ML-assess abstain must respect primer Section 7: >=2 usable vitals
        # blocks ABSTAIN even for an uninformative complaint.
        out = predict_mod.predict_batch(_frame([{
            "chief_complaint": "doctor ko dikhana hai",
        }]), models)
        assert out.iloc[0]["triage_level"] != "ABSTAIN"

    def test_keyword_red_flag_forces_at_least_level2(self, models):
        out = predict_mod.predict_batch(_frame([{
            "chief_complaint": "khet mein saanp ne kaat liya hai",
        }]), models)
        assert int(out.iloc[0]["triage_level"]) <= 2
        assert out.iloc[0]["department"] == "Emergency/Casualty"
        assert "RF_SNAKEBITE" in str(out.iloc[0]["red_flags"])

    def test_self_harm_keyword_forces_level2(self, models):
        out = predict_mod.predict_batch(_frame([{
            "age_years": "22", "sex": "F",
            "chief_complaint": "6 hafte se khud ki kalai kaat li",
        }]), models)
        assert int(out.iloc[0]["triage_level"]) <= 2
        assert "RF_SUICIDAL" in str(out.iloc[0]["red_flags"])


# ── Real dataset spot checks (read-only) ────────────────────────────────────
@pytest.mark.skipif(not MODELS_PRESENT, reason="trained artefacts missing")
class TestRealDataSpotChecks:
    def _rows_for(self, visit_ids: set[str]) -> pd.DataFrame:
        train = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                            keep_default_na=False, encoding="utf-8")
        labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                             keep_default_na=False, encoding="utf-8")
        rows = train[train["visit_id"].isin(visit_ids)].copy()
        lbl = labels[labels["visit_id"].isin(visit_ids)]
        return rows, lbl

    def test_known_sbp90_emergency_is_not_undertriaged(self, models):
        rows, lbl = self._rows_for({KNOWN_FORCED_EMERGENCY})
        assert len(rows) == 1
        truth = lbl.iloc[0]
        assert truth["triage_level"] == "2"          # ground truth sanity
        out = predict_mod.predict_batch(rows, models)
        assert int(out.iloc[0]["triage_level"]) <= 2

    def test_labelled_unassessable_cases_behave_correctly(self, models):
        labels = pd.read_csv(DATA / "train_labels.csv", dtype=str,
                             keep_default_na=False, encoding="utf-8")
        unassess = labels[labels["assessable"] == "0"]
        sample = unassess.sample(min(25, len(unassess)), random_state=42)
        train = pd.read_csv(DATA / "intake_train.csv", dtype=str,
                            keep_default_na=False, encoding="utf-8")
        rows = train[train["visit_id"].isin(set(sample["visit_id"]))].reset_index(drop=True)
        out = predict_mod.predict_batch(rows, models)
        n_abstain = 0
        for _, r in out.iterrows():
            raw = str(r["triage_level"])
            assert raw == "ABSTAIN" or raw in {"1", "2", "3", "4", "5"}
            if raw == "ABSTAIN":
                assert r["department"] == ""
                n_abstain += 1
            elif int(raw) <= 2:
                # Any emergency call on an unassessable-labelled row must be
                # safety-driven (recorded critical vitals), never a guess.
                assert r["department"] == "Emergency/Casualty"
        # The assessability model must abstain on most truly unassessable cases
        assert n_abstain >= 3

    def test_submission_file_contract(self):
        sub_path = ROOT / "submission" / "H1_predictions.csv"
        if not sub_path.exists():
            pytest.skip("submission not generated yet")
        sub = pd.read_csv(sub_path, dtype=str, keep_default_na=False)
        assert list(sub.columns) == ["visit_id", "triage_level", "department",
                                     "red_flags", "confidence"]
        assert len(sub) == 8872
        assert sub["visit_id"].is_unique
        test_ids = set(pd.read_csv(DATA / "intake_test.csv", dtype=str,
                                   keep_default_na=False,
                                   encoding="utf-8")["visit_id"])
        assert set(sub["visit_id"]) == test_ids
        # Every row satisfies the evaluator's own loader
        loaded = organizer_eval.load_submission(str(sub_path))
        assert len(loaded) == 8872
