# HC-01 Safety Report

Scope: the safety properties of the triage prototype. Every threshold below is
transcribed from the organizer's `data/triage_primer.md`; none is invented.
All counts are from executed runs over the real training data.

## 1. Hard-coded rule layer (independent of ML)

`FULL_CODE/safety_engine/escalation_rules.py` implements primer Sections 3
(Steps A/B) and 8 verbatim:

| Rule (recorded, post-cleaning vitals) | Forces |
|---|---|
| SpO2 < 85% (any age) | Level 1 |
| SBP < 80 mmHg, age ≥ 10y | Level 1 |
| SBP below PALS limit < 10y (<60 <1mo; <70 1–12mo; <70+2×age 1–<10y) | Level 1 |
| HR < 60 in a child < 8y (PALS bradycardia) | Level 1 |
| SpO2 < 92% | Level 2 |
| Temp ≤ 35.0 °C (hypothermia) | Level 2 |
| Infant < 3 months with temp ≥ 38.0 °C or < 36.0 °C | Level 2 |
| HR > 180 (<3mo) / > 160 (3mo–3y) / > 140 (3–8y) / >120 or ≤40 (8–16y, ESI v5) / ≥131 or ≤40 (≥16y, NEWS2) | Level 2 |
| SBP ≤ 90 mmHg (≥10y); SBP ≥ 220 mmHg (≥16y) | Level 2 |
| Pregnant (Y): SBP ≥ 160 or DBP ≥ 110 | Level 2 |

Amber advisories (SpO2 92–93%, temp ≥ 39.1 °C, adult HR 111–130, pregnant
140–159 / 90–109) are surfaced to nurses but deliberately do **not** force a
level — forcing them measurably increased over-triage cost.

## 2. Recorded-vital plausibility (primer Section 8)

`safety_engine/safety_checks.py` + `preprocessing/clean_data.py`:
BP 0/0 → "not measured" (missing), inverted systolic/diastolic pairs swapped,
temperatures in the 86–113 band converted °F→°C, out-of-range values (pulse
1544, SpO2 999, temp 3.6/391 observed in data) invalidated to missing **with a
visible warning** rather than silently corrected; missingness itself is a
feature (never imputed to a normal value). "When in doubt, escalate" holds:
NaN comparisons never fire rules, but any plausible critical vital does.

Executed coverage on the 21,455-row training set: forced Level 1 = 99 rows,
forced Level 2 = 292 rows, ABSTAIN-rule candidates = 345, amber advisories =
1,480, vital-plausibility warnings = 540. The engine catches 391 of the 855
ground-truth emergencies from vitals alone (46%); the ML/keyword layers carry
the remainder (final validation emergency recall 98.78%, 2 misses).

## 3. Abstention semantics (primer Section 7)

ABSTAIN ⇔ complaint uninformative **AND** ≤ 1 usable vital. It is never a
Level-5 substitute, never blocks a safety-forced level, and the ML
assessability vote is additionally gated on the same ≤1-usable-vital
condition (this gate removed every false abstain on validation: abstain cost
0.0, with 82/82 abstentions landing on truly unassessable rows). ABSTAIN
rows carry an empty department and route to the nurse-assessment queue lane.

## 4. Escalation that ML cannot undo

Pipeline order is safety-first (`ml/predict.py`): safety-forced Level 1/2
bypass the model entirely; any detected red-flag keyword additionally forces
at least Level 2 with `Emergency/Casualty` routing. In the live application
the backend refuses (HTTP 409) any nurse override that would lower a
safety-engine-forced emergency below Level 2, and `call-next` never
interrupts ongoing consultations; capacity shortfalls raise an explicit
alert instead of silently downgrading priority.

## 5. Verification evidence

- `tests/test_safety.py`: primer-exact boundary tests (e.g. SpO2 84.9/85,
  SBP 59/60 at <1 month, 77/78 at age 4, HR 59/60 under 8y, HR 130/131 adult,
  infant fever cutoff at 0.1y vs 0.3y, pregnancy BP with non-pregnant
  negative), Level-1-over-Level-2 precedence, abstain truth table,
  batch≡single decisions.
- `tests/test_predictions.py`: SpO2 83 → Level 1 + Emergency dept; snakebite
  and self-harm keywords force ≤ Level 2 with matching flags; ABSTAIN blocked
  when ≥ 2 usable vitals; labelled-unassessable rows never guessed into
  non-safety emergencies; submission passes the organizer's loader.
- `tests/test_queue.py`: forced-emergency lowering refused over HTTP;
  priority-only-by-nurse-action; call-next interruption refusal.
- Full suite: **92 passed** (single benign pytest-9/anyio internal
  deprecation warning unrelated to this codebase).

## 6. Limitations & responsible-AI posture

- Synthetic data only; no clinical validation is claimed, and the system must
  never triage real patients.
- The rule layer trusts *recorded* vitals when plausible; deliberately
  mis-entered-but-plausible values could over-escalate (safe direction) but
  cannot be detected by this design.
- Two validation emergencies remain catchable only by human judgement
  (documented in the model report); the human-in-the-loop review and
  nurse-assessment lane exist precisely for such residual uncertainty.
- The tool is clinician-assisting, never clinician-replacing; every output
  shows provenance (`safety_engine` / `ml_model` / `abstain_rule`), reasons,
  and data-quality warnings so staff can audit each recommendation.
