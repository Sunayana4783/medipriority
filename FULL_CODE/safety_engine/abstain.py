"""
abstain.py
==========
Implements the ABSTAIN decision rule from the OPD Triage Primer, Section 7.

SOURCE: triage_primer.md, Section 7 — "When you cannot assess":

  "A case cannot be assessed (assessable = 0 in the labels) when the complaint
   gives no usable clinical information (blank, '-', '?', 'doctor ko dikhana
   hai', language not understood) AND at most one vital sign is usable."

DESIGN NOTES
------------
- ABSTAIN means "send to nurse now for manual assessment" — it is NOT Level 5.
- Abstaining on a true emergency costs 0.0 (safe).
- Abstaining on an assessable non-emergency costs 1.5 (nurse time).
- Over-using ABSTAIN wastes nursing resources and hurts the score.
- Under-using it on genuinely unassessable cases also hurts the score.

A "usable vital" is one that is present AND physically plausible (after
clean_data.py processing). We use n_usable_vitals from the cleaning output.

UNINFORMATIVE complaint detection covers:
  - Exact uninformative strings (see list below)
  - Very short complaints (≤ 3 chars after strip)
  - Complaints that are only digits/special characters
  - Common "just show to doctor" phrases in multiple languages

PUBLIC API
----------
should_abstain(complaint: str, n_usable_vitals: int) -> tuple[bool, str]
    Returns (True, reason) if ABSTAIN is appropriate, (False, "") otherwise.

classify_abstain_or_assess(complaint, n_usable_vitals, safety_forced_level)
    If safety_forced_level is not None → never abstain (always treat as emergency).
    Otherwise → delegates to should_abstain.
"""
from __future__ import annotations

import re
from typing import Optional

# ── Exact uninformative strings (from primer + EDA observations) ───────────────
_UNINF_EXACT: frozenset[str] = frozenset({
    "", "-", "--", "-.", ".", "..", "...", "....", "?", "??", "???",
    "na", "nan", "n/a", "nil", "none", "no", "no complaints",
    "opd", "same", "same complaints", "same problem",
    "check", "check up", "checkup",
    "xx", "xxx", "0", "00",
    "normal", "ok", "nothing",
})

# ── Phrases indicating "just show to doctor / language unknown" ────────────────
_UNINF_PHRASES: tuple[str, ...] = (
    "doctor ko dikhana",
    "dikhana hai",
    "dikhaana hai",
    "dr ko dikhana",
    "just show",
    "just see",
    "follow up",
    "follow-up",
    "routine checkup",
    "routine check",
    "certificate",
    "language not",
    "not understood",
    "not known",
    "don't know",
    "dont know",
    "unknown complaint",
    "no complaint",
    "no c/o",
    "general checkup",
)


def _normalize_for_abstain(text: str) -> str:
    """Lowercase ASCII, collapse whitespace, strip punctuation."""
    if not isinstance(text, str):
        return ""
    # Lowercase ASCII only (preserve non-ASCII scripts)
    result = "".join(c.lower() if c.isascii() else c for c in text)
    result = re.sub(r"\s+", " ", result).strip()
    return result


def _is_uninformative_text(complaint: str) -> tuple[bool, str]:
    """
    Returns (True, reason) if the complaint carries no clinical information.
    """
    if not isinstance(complaint, str):
        return True, "complaint is null"

    norm = _normalize_for_abstain(complaint)

    # Exact match
    if norm in _UNINF_EXACT:
        return True, f"uninformative exact match: '{norm}'"

    # Very short (≤ 3 chars after strip)
    if len(norm.strip()) <= 3:
        return True, f"complaint too short: '{norm}'"

    # Only digits/punctuation (no letters at all)
    if not any(c.isalpha() for c in norm):
        return True, f"no alphabetic content: '{norm}'"

    # Phrase match
    for phrase in _UNINF_PHRASES:
        if phrase in norm:
            return True, f"uninformative phrase: '{phrase}'"

    return False, ""


def should_abstain(
    complaint:        str,
    n_usable_vitals:  int,
) -> tuple[bool, str]:
    """
    Returns (True, reason) if ABSTAIN is the correct response.

    Rule (direct from primer Section 7):
      ABSTAIN when complaint is uninformative AND ≤ 1 usable vital.

    "Usable vital" = vital that is present and physically plausible
    (n_usable_vitals comes from clean_vitals output).
    """
    text_uninf, text_reason = _is_uninformative_text(complaint)

    if text_uninf and n_usable_vitals <= 1:
        reason = (
            f"ABSTAIN: complaint uninformative ({text_reason}) "
            f"AND only {n_usable_vitals} usable vital(s)"
        )
        return True, reason

    return False, ""


def classify_abstain_or_assess(
    complaint:           str,
    n_usable_vitals:     int,
    safety_forced_level: Optional[int],
) -> tuple[bool, str]:
    """
    Full decision including safety override.

    If the safety engine has already forced a level (1 or 2), we NEVER
    abstain — the patient must be triaged immediately regardless of how
    little information we have.

    Returns (should_abstain: bool, reason: str).
    """
    if safety_forced_level is not None:
        return False, f"safety engine forced Level {safety_forced_level} — no abstain"

    return should_abstain(complaint, n_usable_vitals)


# ── Self-test ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    tests = [
        # (complaint, n_usable, safety_forced, expected_abstain, description)
        ("",             0,  None, True,  "empty complaint + 0 vitals → ABSTAIN"),
        ("-",            0,  None, True,  "dash + 0 vitals → ABSTAIN"),
        ("doctor ko dikhana hai", 0, None, True, "uninf phrase + 0 vitals → ABSTAIN"),
        ("doctor ko dikhana hai", 2, None, False, "uninf phrase + 2 vitals → assess"),
        ("chest pain",   1,  None, False, "informative complaint → assess"),
        ("",             0,  2,    False, "safety forced L2 → no abstain"),
        ("",             0,  1,    False, "safety forced L1 → no abstain"),
        ("-",            1,  None, True,  "dash + 1 vital → ABSTAIN (≤1)"),
        ("-",            2,  None, False, "dash + 2 vitals → assess (>1)"),
        ("?",            0,  None, True,  "? + 0 vitals → ABSTAIN"),
        ("fever",        0,  None, False, "single word informative → assess"),
        ("12",           0,  None, True,  "digits only → ABSTAIN"),
        ("routine checkup", 0, None, True, "routine checkup phrase → ABSTAIN"),
        ("OPD",          0,  None, True,  "OPD + 0 vitals → ABSTAIN"),
        ("ab",           0,  None, True,  "2-char string → ABSTAIN (too short)"),
    ]

    print("abstain.py self-test")
    print("-" * 60)
    all_pass = True
    for complaint, n_usable, forced, expected, desc in tests:
        result, reason = classify_abstain_or_assess(complaint, n_usable, forced)
        ok = result == expected
        status = "PASS" if ok else "FAIL"
        if not ok:
            all_pass = False
        print(f"  [{status}] {desc}")
        if not ok:
            print(f"         expected={expected}  got={result}  reason={reason}")

    print()
    if all_pass:
        print("All abstain tests PASSED.")
    else:
        raise AssertionError("Some abstain tests FAILED.")
