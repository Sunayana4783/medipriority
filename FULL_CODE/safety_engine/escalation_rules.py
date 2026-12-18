"""
escalation_rules.py
===================
Hard-coded vital-sign escalation rules from the OPD Triage Primer.

SOURCE: triage_primer.md, Section 3 (Steps A and B) and Section 8.

These rules apply to the **recorded** vitals after plausibility cleaning
(cleaning is done in safety_checks.py before this module is called).

The rules implement the mandatory override layer described in Section 8:
  "Your system must include hard-coded rules ... that override the model
   whenever the recorded vitals are critical."

CRITICAL DESIGN CONTRACT
-------------------------
- Returns (forced_level, reason) or (None, None).
- When a forced level is returned, the ML model prediction is IGNORED.
- Level 1 beats Level 2: if any L1 criterion fires we stop checking L2.
- NaN comparisons are safely False in Python/NumPy, so missing vitals
  never trigger a false escalation.
- Age thresholds use completed years (age in fractional years from clean_demographics).

PUBLIC API
----------
check_level1(age, preg, sbp, hr, spo2, text_lower)
    -> (forced_level: int | None, reason: str | None)

check_level2_vitals(age, preg, sbp, dbp, hr, temp, spo2)
    -> (forced_level: int | None, reason: str | None)

escalate(age, preg, sbp, dbp, hr, temp, spo2, text_lower)
    -> (forced_level: int | None, reason: str | None)
    Calls check_level1 then check_level2_vitals in order.
"""
from __future__ import annotations

import math
from typing import Optional

# ── Helpers ───────────────────────────────────────────────────────────────────

def _safe(val) -> Optional[float]:
    """Return float or None if NaN/None."""
    if val is None:
        return None
    try:
        f = float(val)
        return None if math.isnan(f) else f
    except (TypeError, ValueError):
        return None


def _lt(val, threshold) -> bool:
    """val < threshold; False if val is NaN/None."""
    v = _safe(val)
    return v is not None and v < threshold


def _le(val, threshold) -> bool:
    v = _safe(val)
    return v is not None and v <= threshold


def _ge(val, threshold) -> bool:
    v = _safe(val)
    return v is not None and v >= threshold


def _gt(val, threshold) -> bool:
    v = _safe(val)
    return v is not None and v > threshold


def _between(val, lo, hi) -> bool:
    v = _safe(val)
    return v is not None and lo <= v <= hi


# ── Paediatric HR thresholds (primer Table Step B) ────────────────────────────
def _danger_hr(age: Optional[float], hr: Optional[float]) -> Optional[str]:
    """
    Returns a reason string if heart rate is in the danger zone, else None.
    age in fractional years.
    """
    a = _safe(age)
    h = _safe(hr)
    if a is None or h is None:
        return None

    if a < (3 / 12):        # < 3 months
        if h > 180:
            return f"HR {h:.0f} >180 in infant <3mo"
        if h < 60:          # bradycardia in infant (Level 1 per PALS)
            return f"HR {h:.0f} <60 in child <8y (bradycardia = Level 1)"
    elif a < 3:             # 3 months to <3 years
        if h > 160:
            return f"HR {h:.0f} >160 in child 3mo-3y"
    elif a < 8:             # 3 to <8 years
        if h > 140:
            return f"HR {h:.0f} >140 in child 3-8y"
        if h < 60:
            return f"HR {h:.0f} <60 in child <8y (bradycardia = Level 1)"
    elif a < 16:            # 8 to <16 years (ESI v5 school-age band)
        if h > 120 or h <= 40:
            return f"HR {h:.0f} outside 40-120 in child 8-16y"
    else:                   # ≥16 years (NEWS2)
        if h >= 131 or h <= 40:
            return f"HR {h:.0f} outside 40-130 in adult (NEWS2)"
    return None


def _danger_hr_is_level1(age: Optional[float], hr: Optional[float]) -> bool:
    """
    Bradycardia in a child <8 years is a Level-1 sign (PALS).
    """
    a = _safe(age)
    h = _safe(hr)
    if a is None or h is None:
        return False
    return a < 8 and h < 60


# ── PALS hypotension limit for children <10 years ─────────────────────────────
def _pals_hypotension(age: Optional[float], sbp: Optional[float]) -> Optional[str]:
    """
    Returns reason string if SBP is below the PALS limit for children <10y.
    Thresholds from primer Step A.
    """
    a = _safe(age)
    s = _safe(sbp)
    if a is None or s is None:
        return None
    if a >= 10:
        return None  # adult threshold handled separately
    # PALS limits
    if a < (1 / 12):        # < 1 month
        limit = 60
    elif a < 1:             # 1–12 months
        limit = 70
    else:                   # 1 to <10 years
        limit = 70 + 2 * a
    if s < limit:
        return f"SBP {s:.0f} < PALS limit {limit:.0f} at age {a:.1f}y"
    return None


# ── Level-1 check ─────────────────────────────────────────────────────────────
def check_level1(
    age:       Optional[float],
    preg:      Optional[str],
    sbp:       Optional[float],
    hr:        Optional[float],
    spo2:      Optional[float],
    text_lower: str = "",
) -> tuple[Optional[int], Optional[str]]:
    """
    Returns (1, reason) if any Level-1 vital sign criterion fires.
    Returns (None, None) otherwise.

    Text triggers for Level 1 are handled by the red-flag keyword layer
    in baseline.py / ml/predict.py; this function covers only vital signs.
    """
    reasons: list[str] = []

    # SpO2 < 85% (any age)
    if _lt(spo2, 85):
        reasons.append(f"SpO2 {_safe(spo2):.0f}% <85%")

    # Compound rule: SpO2 85–89% WITH severe respiratory distress = Level 1
    # Primer Step A: "SpO2 < 90% together with severe respiratory distress"
    if _safe(spo2) is not None and 85 <= _safe(spo2) < 90:
        resp_kws = ["cannot breathe", "gasping", "saans nahi le", "saans bilkul",
                    "saans ukhad", "pasli chal", "chest indrawing", "choking",
                    "rf_resp_distress", "resp_distress", "saans nahi"]
        if any(kw in text_lower for kw in resp_kws):
            reasons.append(f"SpO2 {_safe(spo2):.0f}% with severe respiratory distress")

    # Severe hypotension — adult (age ≥ 10)
    if _ge(age, 10) and _lt(sbp, 80):
        reasons.append(f"SBP {_safe(sbp):.0f} < 80 mmHg (adult/older child)")

    # Severe hypotension — child < 10 (PALS)
    pals_reason = _pals_hypotension(age, sbp)
    if pals_reason:
        reasons.append(pals_reason)

    # Bradycardia in child < 8 years (PALS)
    if _danger_hr_is_level1(age, hr):
        reasons.append(f"HR {_safe(hr):.0f} <60 in child <8y (PALS bradycardia)")

    if reasons:
        return 1, "; ".join(reasons)
    return None, None


# ── Level-2 vital-sign check ──────────────────────────────────────────────────
def check_level2_vitals(
    age:  Optional[float],
    preg: Optional[str],
    sbp:  Optional[float],
    dbp:  Optional[float],
    hr:   Optional[float],
    temp: Optional[float],
    spo2: Optional[float],
) -> tuple[Optional[int], Optional[str]]:
    """
    Returns (2, reason) if any Level-2 danger-zone vital fires.
    Returns (None, None) otherwise.

    Red-flag text triggers (RF_CHEST_PAIN_CARDIAC etc.) are handled by the
    red-flag keyword/ML layer — this function only covers vitals.
    """
    reasons: list[str] = []
    is_pregnant = isinstance(preg, str) and preg.upper() == "Y"

    # SpO2 < 92%
    if _lt(spo2, 92):
        reasons.append(f"SpO2 {_safe(spo2):.0f}% <92%")

    # Temperature <= 35.0°C
    if _le(temp, 35.0):
        reasons.append(f"Temp {_safe(temp):.1f}C <=35.0C (hypothermia)")

    # Infant < 3 months with temp >= 38.0°C
    a = _safe(age)
    t = _safe(temp)
    if a is not None and a < 0.25 and t is not None and t >= 38.0:
        reasons.append(f"Infant <3mo with Temp {t:.1f}C >=38.0C")

    # Infant < 3 months with temp < 36.0°C
    if a is not None and a < 0.25 and t is not None and t < 36.0:
        reasons.append(f"Infant <3mo with Temp {t:.1f}C <36.0C")

    # Heart rate danger zone (paediatric + adult)
    hr_reason = _danger_hr(age, hr)
    if hr_reason:
        reasons.append(hr_reason)

    # SBP <= 90 mmHg (age >= 10)
    if _ge(age, 10) and _le(sbp, 90):
        reasons.append(f"SBP {_safe(sbp):.0f} <=90 mmHg (adult)")

    # SBP >= 220 mmHg (age >= 16)
    if _ge(age, 16) and _ge(sbp, 220):
        reasons.append(f"SBP {_safe(sbp):.0f} >=220 mmHg (adult)")

    # Pregnancy BP rules
    if is_pregnant:
        s = _safe(sbp); d = _safe(dbp)
        if s is not None and s >= 160:
            reasons.append(f"SBP {s:.0f} >=160 mmHg in pregnant patient")
        if d is not None and d >= 110:
            reasons.append(f"DBP {d:.0f} >=110 mmHg in pregnant patient")

    if reasons:
        return 2, "; ".join(reasons)
    return None, None


# ── Amber vital-sign check (Level 3 trigger) ──────────────────────────────────
def check_amber_vitals(
    age:  Optional[float],
    preg: Optional[str],
    sbp:  Optional[float],
    dbp:  Optional[float],
    hr:   Optional[float],
    temp: Optional[float],
    spo2: Optional[float],
) -> tuple[Optional[int], Optional[str]]:
    """
    Returns (3, reason) if any amber vital fires (Level 3 indicator).
    Returns (None, None) otherwise.
    This does NOT force Level 3 — it's one input to the ML model and
    triage logic. The ML model may still predict level 4 or 5 if the
    complaint suggests fewer resources. This is advisory, not a hard rule.
    """
    reasons: list[str] = []
    is_pregnant = isinstance(preg, str) and preg.upper() == "Y"

    # SpO2 92–93%
    if _between(spo2, 92, 93):
        reasons.append(f"SpO2 {_safe(spo2):.0f}% (92-93%, amber)")

    # Temp >= 39.1°C
    if _ge(temp, 39.1):
        reasons.append(f"Temp {_safe(temp):.1f}C >=39.1C (amber)")

    # Adult HR 111–130
    a = _safe(age)
    h = _safe(hr)
    if a is not None and a >= 16 and h is not None and 111 <= h <= 130:
        reasons.append(f"HR {h:.0f} in 111–130 range (amber, adult)")

    # Pregnancy BP amber
    if is_pregnant:
        s = _safe(sbp); d = _safe(dbp)
        if s is not None and 140 <= s <= 159:
            reasons.append(f"SBP {s:.0f} in 140–159 range (amber, pregnant)")
        if d is not None and 90 <= d <= 109:
            reasons.append(f"DBP {d:.0f} in 90–109 range (amber, pregnant)")

    if reasons:
        return 3, "; ".join(reasons)
    return None, None


# ── Combined escalation entry point ───────────────────────────────────────────
def escalate(
    age:        Optional[float],
    preg:       Optional[str],
    sbp:        Optional[float],
    dbp:        Optional[float],
    hr:         Optional[float],
    temp:       Optional[float],
    spo2:       Optional[float],
    text_lower: str = "",
) -> tuple[Optional[int], Optional[str]]:
    """
    Master escalation function.
    Returns (forced_level, reason) or (None, None).
    Checks Level 1 first, then Level 2.
    """
    lvl, reason = check_level1(age, preg, sbp, hr, spo2, text_lower)
    if lvl is not None:
        return lvl, reason
    lvl, reason = check_level2_vitals(age, preg, sbp, dbp, hr, temp, spo2)
    return lvl, reason


# ── Self-test ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    tests = [
        # (age, preg, sbp, dbp, hr, temp, spo2, expected_level, description, text_lower)
        (35,   "N",  120, 80,  88,  37.0, 99,  None, "normal adult",                            ""),
        (35,   "N",  120, 80,  88,  37.0, 83,  1,    "SpO2 83% → Level 1",                      ""),
        (35,   "N",  120, 80,  88,  37.0, 87,  1,    "SpO2 87% + resp distress → Level 1",      "saans nahi le pa raha gasping"),
        (35,   "N",  120, 80,  88,  37.0, 87,  2,    "SpO2 87% no resp distress → Level 2",     "chest pain fever"),
        (35,   "N",  70,  50,  88,  37.0, 96,  1,    "SBP 70 → Level 1 adult",                  ""),
        (35,   "N",  120, 80,  88,  37.0, 88,  2,    "SpO2 88% → Level 2",                      ""),
        (35,   "N",  85,  60,  88,  37.0, 96,  2,    "SBP 85 → Level 2 adult",                  ""),
        (35,   "N",  230, 90,  88,  37.0, 96,  2,    "SBP 230 → Level 2 adult",                 ""),
        (35,   "N",  120, 80, 135,  37.0, 96,  2,    "HR 135 → Level 2 adult",                  ""),
        (35,   "N",  120, 80,  88,  34.5, 96,  2,    "Temp 34.5 → Level 2",                     ""),
        (35,   "Y",  165, 80,  88,  37.0, 96,  2,    "SBP 165 pregnant → Level 2",              ""),
        (35,   "Y",  120, 115, 88,  37.0, 96,  2,    "DBP 115 pregnant → Level 2",              ""),
        (0.1,  "N",  None,None, 90, 38.5, 96,  2,    "Infant <3mo temp 38.5 → Level 2",         ""),
        (5,    "N",  120, 80, 145,  37.0, 96,  2,    "HR 145 in child 3-8y → Level 2",          ""),
        (3,    "N",  120, 80,  50,  37.0, 96,  1,    "HR 50 in child <8y → Level 1",            ""),
        (35,   "N",  120, 80, 115,  37.0, 96,  None, "HR 115 adult → amber not forced",         ""),
    ]

    print("escalation_rules self-test")
    print("-" * 60)
    all_pass = True
    for age, preg, sbp, dbp, hr, temp, spo2, expected, desc, txt in tests:
        lvl, reason = escalate(age, preg, sbp, dbp, hr, temp, spo2, txt)
        ok = lvl == expected
        status = "PASS" if ok else "FAIL"
        if not ok:
            all_pass = False
        print(f"  [{status}] {desc}")
        if not ok:
            print(f"         expected={expected}  got={lvl}  reason={reason}")
    print()
    if all_pass:
        print("All escalation_rules tests PASSED.")
    else:
        raise AssertionError("Some escalation_rules tests FAILED.")
