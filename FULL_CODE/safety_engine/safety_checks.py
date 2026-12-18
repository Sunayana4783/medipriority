"""
safety_checks.py
================
Vital plausibility checks and the unified safety interface.

This module sits between the raw intake data and the ML model.
It is the entry point called by the prediction pipeline.

RESPONSIBILITIES
----------------
1. Apply vital-sign plausibility checks (is this value believable?).
2. Run the escalation rules → may force Level 1 or 2.
3. Run the abstain check → may force ABSTAIN.
4. Return a SafetyDecision dataclass with everything the caller needs.

PRINCIPLE: "When in doubt, escalate."
  - A temperature of 101.3 in a °C column is almost certainly °F → convert.
  - BP 0/0 means "not measured" → treat as missing.
  - SpO2 999 is a typo → treat as missing.
  - Pulse 1544 is a data-entry error → treat as missing.
  These are handled by clean_data.py; safety_checks.py receives already-
  cleaned vitals and adds the final escalation and abstain decisions.

PUBLIC API
----------
SafetyDecision  (dataclass)
    forced_level : int | None   — 1, 2, or None (no forced level)
    should_abstain: bool
    reason        : str         — human-readable explanation
    warnings      : list[str]   — data quality warnings

run_safety_checks(row: dict | pd.Series) -> SafetyDecision
    Takes a single patient row (raw intake), runs all checks.

run_safety_checks_batch(df: pd.DataFrame) -> list[SafetyDecision]
    Vectorised version for a whole DataFrame.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from safety_engine.escalation_rules import escalate, check_amber_vitals
from safety_engine.abstain import classify_abstain_or_assess
from preprocessing.clean_data import clean_vitals, clean_demographics, get_age_and_preg


@dataclass
class SafetyDecision:
    """Result of the safety engine for one patient."""
    forced_level:    Optional[int]   = None
    should_abstain:  bool            = False
    reason:          str             = ""
    warnings:        list[str]       = field(default_factory=list)
    amber_level:     Optional[int]   = None   # advisory Level-3 indicator
    amber_reason:    str             = ""
    n_usable_vitals: int             = 0      # usable (plausible) vital count

    @property
    def is_emergency(self) -> bool:
        return self.forced_level in (1, 2)

    @property
    def final_level(self) -> Optional[str]:
        """
        Returns 'ABSTAIN', a forced level as str, or None (let ML decide).
        """
        if self.should_abstain:
            return "ABSTAIN"
        if self.forced_level is not None:
            return str(self.forced_level)
        return None


def _build_single_row_df(row) -> pd.DataFrame:
    """Convert a dict or Series to a one-row DataFrame."""
    if isinstance(row, pd.Series):
        return row.to_frame().T.reset_index(drop=True)
    if isinstance(row, dict):
        return pd.DataFrame([row])
    raise TypeError(f"Expected dict or pd.Series, got {type(row)}")


def run_safety_checks(row) -> SafetyDecision:
    """
    Run all safety checks on a single patient row.

    Parameters
    ----------
    row : dict or pd.Series
        One row from intake_train.csv / intake_test.csv.

    Returns
    -------
    SafetyDecision
    """
    df  = _build_single_row_df(row)
    v   = clean_vitals(df).iloc[0]
    age_s, preg_s = get_age_and_preg(df)
    age  = float(age_s.iloc[0]) if not pd.isna(age_s.iloc[0]) else None
    preg = str(preg_s.iloc[0])

    sbp  = v["sbp"]  if not pd.isna(v["sbp"])  else None
    dbp  = v["dbp"]  if not pd.isna(v["dbp"])  else None
    hr   = v["hr"]   if not pd.isna(v["hr"])   else None
    temp = v["temp"] if not pd.isna(v["temp"]) else None
    spo2 = v["spo2"] if not pd.isna(v["spo2"]) else None
    n_usable = int(v["n_usable_vitals"])

    complaint = str(row.get("chief_complaint", "") if isinstance(row, dict)
                    else row["chief_complaint"])

    # Build data quality warnings
    warnings: list[str] = []
    if v["sbp_invalid"] or v["dbp_invalid"]:
        warnings.append("BP value out of plausible range - treated as missing")
    if v["hr_invalid"]:
        warnings.append(f"Pulse {row.get('pulse_bpm', '?')} out of plausible range - treated as missing")
    if v["temp_invalid"]:
        warnings.append(f"Temperature {row.get('temp_c', '?')} out of plausible range - treated as missing")
    if v["spo2_invalid"]:
        warnings.append(f"SpO2 {row.get('spo2_pct', '?')} out of plausible range - treated as missing")

    # ── Run escalation rules ──────────────────────────────────────────────────
    text_lower = complaint.lower() if complaint else ""
    forced_level, esc_reason = escalate(age, preg, sbp, dbp, hr, temp, spo2, text_lower)

    # ── Run abstain check ─────────────────────────────────────────────────────
    do_abstain, abs_reason = classify_abstain_or_assess(complaint, n_usable, forced_level)

    # ── Amber advisory ────────────────────────────────────────────────────────
    amber_lvl, amber_reason = check_amber_vitals(age, preg, sbp, dbp, hr, temp, spo2)

    return SafetyDecision(
        forced_level   = forced_level,
        should_abstain = do_abstain,
        reason         = esc_reason or abs_reason or "",
        warnings       = warnings,
        amber_level    = amber_lvl,
        amber_reason   = amber_reason or "",
        n_usable_vitals = n_usable,
    )


def run_safety_checks_batch(df: pd.DataFrame) -> list[SafetyDecision]:
    """
    Run safety checks on a whole DataFrame.
    Returns a list of SafetyDecision in the same row order.
    """
    # Compute cleaned vitals and demographics in bulk for efficiency
    v_df = clean_vitals(df)
    age_s, preg_s = get_age_and_preg(df)

    results: list[SafetyDecision] = []
    for i in range(len(df)):
        row_v   = v_df.iloc[i]
        age     = float(age_s.iloc[i])  if not pd.isna(age_s.iloc[i])  else None
        preg    = str(preg_s.iloc[i])
        sbp     = row_v["sbp"]  if not pd.isna(row_v["sbp"])  else None
        dbp     = row_v["dbp"]  if not pd.isna(row_v["dbp"])  else None
        hr      = row_v["hr"]   if not pd.isna(row_v["hr"])   else None
        temp    = row_v["temp"] if not pd.isna(row_v["temp"]) else None
        spo2    = row_v["spo2"] if not pd.isna(row_v["spo2"]) else None
        n_use   = int(row_v["n_usable_vitals"])
        complaint = str(df.iloc[i]["chief_complaint"]) if "chief_complaint" in df.columns else ""

        warnings: list[str] = []
        if row_v["sbp_invalid"] or row_v["dbp_invalid"]:
            warnings.append("BP value out of plausible range - treated as missing")
        if row_v["hr_invalid"]:
            warnings.append("Pulse out of plausible range - treated as missing")
        if row_v["temp_invalid"]:
            warnings.append("Temperature out of plausible range - treated as missing")
        if row_v["spo2_invalid"]:
            warnings.append("SpO2 out of plausible range - treated as missing")

        text_lower = complaint.lower() if complaint else ""
        forced_level, esc_reason = escalate(age, preg, sbp, dbp, hr, temp, spo2, text_lower)
        do_abstain, abs_reason   = classify_abstain_or_assess(complaint, n_use, forced_level)
        amber_lvl, amber_reason  = check_amber_vitals(age, preg, sbp, dbp, hr, temp, spo2)

        results.append(SafetyDecision(
            forced_level   = forced_level,
            should_abstain = do_abstain,
            reason         = esc_reason or abs_reason or "",
            warnings       = warnings,
            amber_level    = amber_lvl,
            amber_reason   = amber_reason or "",
            n_usable_vitals = n_use,
        ))

    return results


# ── Self-test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    from pathlib import Path
    _FC = Path(__file__).resolve().parents[1]
    if str(_FC) not in sys.path:
        sys.path.insert(0, str(_FC))

    import pandas as pd

    root   = Path(__file__).resolve().parents[2]
    train  = pd.read_csv(root / "data" / "intake_train.csv",
                         dtype=str, keep_default_na=False, encoding="utf-8")
    labels = pd.read_csv(root / "data" / "train_labels.csv",
                         dtype=str, keep_default_na=False, encoding="utf-8")

    print("Running safety checks on full training set...")
    decisions = run_safety_checks_batch(train)

    n_forced1  = sum(1 for d in decisions if d.forced_level == 1)
    n_forced2  = sum(1 for d in decisions if d.forced_level == 2)
    n_abstain  = sum(1 for d in decisions if d.should_abstain)
    n_amber    = sum(1 for d in decisions if d.amber_level == 3)
    n_warnings = sum(1 for d in decisions if d.warnings)

    print(f"  Safety engine decisions on training set ({len(decisions)} rows):")
    print(f"    Forced Level 1   : {n_forced1:>5}")
    print(f"    Forced Level 2   : {n_forced2:>5}")
    print(f"    ABSTAIN          : {n_abstain:>5}")
    print(f"    Amber advisory   : {n_amber:>5}")
    print(f"    Data warnings    : {n_warnings:>5}")

    # Validate: forced levels should map to emergencies
    forced_ids = set()
    for i, d in enumerate(decisions):
        if d.forced_level in (1, 2):
            forced_ids.add(train.iloc[i]["visit_id"])

    true_emerg = set(labels.loc[labels["true_emergency"] == "1", "visit_id"])
    # Safety engine may catch fewer emergencies than labels (some are text-only)
    # It should NOT catch any non-emergencies as Level 1
    l1_forced_ids = {train.iloc[i]["visit_id"]
                     for i, d in enumerate(decisions) if d.forced_level == 1}
    l1_in_labels = labels.set_index("visit_id").loc[
        list(l1_forced_ids), "triage_level"].astype(int)
    non_emerg_as_l1 = (l1_in_labels > 2).sum()
    print(f"\n  Validation:")
    print(f"    True emergencies in labels        : {len(true_emerg)}")
    print(f"    Safety-forced Level 1 or 2        : {len(forced_ids)}")
    print(f"    Safety-forced L1 that are non-emerg: {non_emerg_as_l1}")

    print()

    # Sample a few known emergency rows and check
    emerg_rows = labels[labels["true_emergency"] == "1"].head(5)
    print("  Spot-check on known emergencies:")
    for _, lrow in emerg_rows.iterrows():
        irow = train[train["visit_id"] == lrow["visit_id"]].iloc[0]
        d = run_safety_checks(irow)
        print(f"    {lrow['visit_id']}  true_level={lrow['triage_level']}  "
              f"forced={d.forced_level}  abstain={d.should_abstain}  "
              f"reason={d.reason[:60]}")

    print()
    print("Safety checks complete.")
