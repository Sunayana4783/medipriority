"""
Unit tests for the safety engine: primer-exact escalation thresholds,
amber advisories, the abstain rule, and the unified decision object.

Run from teamID_H1/FULL_CODE:
    py -3 -m pytest tests/test_safety.py -q
"""
from __future__ import annotations

import pandas as pd
import pytest

from safety_engine.escalation_rules import (
    escalate, check_level1, check_level2_vitals, check_amber_vitals,
)
from safety_engine.abstain import should_abstain, classify_abstain_or_assess
from safety_engine.safety_checks import run_safety_checks, run_safety_checks_batch


# ── Level 1 (primer Step A) ──────────────────────────────────────────────────
class TestLevel1:
    @pytest.mark.parametrize("spo2,expect", [(84.9, 1), (85.0, None), (None, None)])
    def test_spo2_below_85(self, spo2, expect):
        lvl, reason = check_level1(age=35, preg="N", sbp=120, hr=88, spo2=spo2)
        assert lvl == expect
        if lvl == 1:
            assert "<85%" in reason

    def test_compound_spo2_resp_distress(self):
        """SpO2 85–89% WITH resp distress keywords → Level 1 (primer Step A compound rule)."""
        lvl, _ = check_level1(age=35, preg="N", sbp=120, hr=88, spo2=87,
                               text_lower="saans nahi le pa raha")
        assert lvl == 1
        # SpO2 87% WITHOUT resp distress → Level 2 only (not Level 1)
        lvl2, _ = check_level1(age=35, preg="N", sbp=120, hr=88, spo2=87,
                                text_lower="chest pain mild")
        assert lvl2 is None

    def test_adult_systolic_below_80(self):
        lvl, reason = check_level1(age=35, preg="N", sbp=79, hr=88, spo2=95)
        assert lvl == 1 and "< 80" in reason

    def test_child_pals_hypotension_limits(self):
        kw = dict(preg="N", hr=90, spo2=96)
        # <1 month: limit 60
        assert check_level1(age=0.05, sbp=59, **kw)[0] == 1
        assert check_level1(age=0.05, sbp=60, **kw)[0] is None
        # 1–12 months: limit 70
        assert check_level1(age=0.5, sbp=69, **kw)[0] == 1
        assert check_level1(age=0.5, sbp=70, **kw)[0] is None
        # 1–10y: 70 + 2*age
        assert check_level1(age=4, sbp=77, **kw)[0] == 1      # limit 78
        assert check_level1(age=4, sbp=78, **kw)[0] is None

    def test_bradycardia_child_under_8(self):
        kw = dict(preg="N", sbp=120, spo2=96)
        assert check_level1(age=5, hr=59, **kw)[0] == 1
        assert check_level1(age=5, hr=60, **kw)[0] is None


# ── Level 2 (primer Step B danger-zone vitals) ───────────────────────────────
class TestLevel2:
    @pytest.mark.parametrize("spo2,expect", [(91.9, 2), (92.0, None)])
    def test_spo2_below_92(self, spo2, expect):
        assert check_level2_vitals(35, "N", 120, 80, 80, 37, spo2)[0] == expect

    def test_hypothermia(self):
        lvl, reason = check_level2_vitals(35, "N", 120, 80, 80, 35.0, 96)
        assert lvl == 2 and "35.0" in reason

    def test_infant_fever_and_cold(self):
        kw = dict(preg="N", sbp=90, dbp=60, hr=130, spo2=96)
        assert check_level2_vitals(age=0.1, temp=38.0, **kw)[0] == 2
        # 0.3y (~3.6 months) is past the under-3-months fever rule
        assert check_level2_vitals(age=0.3, temp=38.0, **kw)[0] is None
        assert check_level2_vitals(age=0.1, temp=35.9, **kw)[0] == 2

    @pytest.mark.parametrize("age,hr,expect", [
        (0.1, 181, 2), (0.1, 180, None),      # <3mo band
        (1.0, 161, 2), (1.0, 160, None),      # 3mo–3y band
        (5.0, 141, 2), (5.0, 140, None),      # 3–8y band
        (10.0, 121, 2), (10.0, 120, None),    # 8–16y band (ESI v5)
        (10.0, 40, 2),                        # <=40 also danger in that band
        (30.0, 131, 2), (30.0, 130, None),    # adult NEWS2
        (30.0, 40, 2),
    ])
    def test_heart_rate_bands(self, age, hr, expect):
        assert check_level2_vitals(age, "N", 120, 80, hr, 37, 96)[0] == expect

    def test_adult_sbp_bounds(self):
        assert check_level2_vitals(35, "N", 90, 60, 80, 37, 96)[0] == 2
        assert check_level2_vitals(35, "N", 220, 120, 80, 37, 96)[0] == 2
        assert check_level2_vitals(15, "N", 90, 60, 80, 37, 96)[0] == 2

    def test_pregnancy_bp_rules(self):
        assert check_level2_vitals(28, "Y", 160, 100, 80, 37, 96)[0] == 2
        assert check_level2_vitals(28, "Y", 150, 110, 80, 37, 96)[0] == 2
        assert check_level2_vitals(28, "N", 150, 100, 80, 37, 96)[0] is None

    def test_missing_vitals_never_escalate(self):
        assert escalate(35, "N", None, None, None, None, None) == (None, None)


# ── Amber advisories (advisory only, never a forced level) ──────────────────
class TestAmber:
    def test_amber_conditions(self):
        assert check_amber_vitals(35, "N", 120, 80, 80, 37, 92.5)[0] == 3
        assert check_amber_vitals(35, "N", 120, 80, 80, 39.1, 96)[0] == 3
        assert check_amber_vitals(35, "N", 120, 80, 120, 37, 96)[0] == 3
        assert check_amber_vitals(28, "Y", 145, 95, 80, 37, 96)[0] == 3

    def test_amber_is_advisory_in_safety_decision(self):
        row = {"age_years": "35", "age_months": "", "sex": "M", "pregnant": "",
               "arrival_mode": "walk-in", "bp_systolic": "120", "bp_diastolic": "80",
               "pulse_bpm": "120", "temp_c": "37", "spo2_pct": "98",
               "chief_complaint": "halka dard"}
        d = run_safety_checks(row)
        assert d.forced_level is None and d.amber_level == 3


# ── Escalation precedence ────────────────────────────────────────────────────
class TestPrecedence:
    def test_level1_beats_level2(self):
        lvl, _ = escalate(35, "N", 70, 50, 135, 34.5, 84)
        assert lvl == 1


# ── Abstain rule (primer Section 7) ──────────────────────────────────────────
class TestAbstain:
    @pytest.mark.parametrize("complaint,n_usable,expect", [
        ("", 0, True), ("-", 1, True), ("?", 0, True),
        ("doctor ko dikhana hai", 0, True),
        ("doctor ko dikhana hai", 2, False),   # vitals present -> assessable
        ("chest pain", 0, False),              # informative -> assessable
        ("-", 2, False),
        ("12", 0, True),
        ("ab", 0, True),
    ])
    def test_should_abstain(self, complaint, n_usable, expect):
        assert should_abstain(complaint, n_usable)[0] is expect

    def test_safety_forced_level_blocks_abstain(self):
        abstain, reason = classify_abstain_or_assess("-", 0, safety_forced_level=2)
        assert abstain is False and "forced" in reason


# ── Unified decision object ──────────────────────────────────────────────────
class TestSafetyDecisionObject:
    def _row(self, **kw):
        base = {
            "visit_id": "OPD-T0000009", "arrival_ts": "2026-08-03T08:00:00",
            "age_years": "35", "age_months": "", "sex": "M", "pregnant": "",
            "arrival_mode": "walk-in", "bp_systolic": "120", "bp_diastolic": "80",
            "pulse_bpm": "80", "temp_c": "37", "spo2_pct": "98",
            "chief_complaint": "sir dard", "known_conditions": "",
            "current_medications": "",
        }
        base.update(kw)
        return base

    def test_batch_matches_single(self):
        df = pd.DataFrame([
            self._row(), self._row(spo2_pct="83"),
            self._row(chief_complaint="-", bp_systolic="", pulse_bpm="",
                      temp_c="", spo2_pct=""),
        ])
        batch = run_safety_checks_batch(df)
        for i, row in df.iterrows():
            single = run_safety_checks(row)
            assert batch[i].forced_level == single.forced_level
            assert batch[i].should_abstain == single.should_abstain
            assert batch[i].n_usable_vitals == single.n_usable_vitals

    def test_emergency_properties(self):
        d = run_safety_checks(self._row(spo2_pct="83"))
        assert d.is_emergency and d.final_level == "1"
        assert "SpO2" in d.reason

    def test_abstain_final_level_and_no_emergency(self):
        d = run_safety_checks(self._row(chief_complaint="-", bp_systolic="",
                                        pulse_bpm="", temp_c="", spo2_pct=""))
        assert d.final_level == "ABSTAIN" and not d.is_emergency

    def test_warnings_reported_for_implausible_vitals(self):
        d = run_safety_checks(self._row(pulse_bpm="1544", temp_c="391",
                                        spo2_pct="999"))
        assert len(d.warnings) == 3
