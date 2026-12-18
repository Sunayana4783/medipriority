# HC-01 Model Evaluation Report

All numbers below are produced by executed runs recorded in
`FULL_CODE/models/*.json` (triage/department/red_flag/assessability results and
`evaluation_report.json`). Nothing here is extrapolated or assumed.

## 1. Evaluation protocol

- Dataset: 21,455 labelled training visits (2026-08-03 … 2026-08-29).
- Split: **time-based** 80/20 (`feature_engineering.make_train_val_split`,
  sorted by `arrival_ts`): 17,164 train / 4,291 validation rows; the held-out
  test window (2026-08-30 …) is never touched during training or tuning.
- Scorer: the organizer's `evaluate.py` executed programmatically
  (`ml/evaluate_models.py`) on BOTH our pipeline and the organizer's
  `baseline/baseline.py` over the identical validation rows.
- Primary metric: `0.6*safety + 0.2*emergency_recall + 0.1*dept_accuracy
  + 0.1*red_flag_F1`, range [-0.6, 1.0].

## 2. Headline comparison (validation, n = 4,291; 164 true emergencies)

| Metric | HC-01 pipeline | Organizer baseline | Delta |
|---|---|---|---|
| **Primary score** | **0.48781** | 0.45027 | **+0.0375** |
| Emergency recall | **0.98781** (162/164) | 0.53049 | +0.4573 |
| Missed emergencies | **2** | 77 | −75 |
| Normalised safety score | 0.33037 | 0.40865 | −0.0783 |
| Team cost vs level-4 reference | 4,222.0 / 6,305.0 | 3,728.0 / 6,305.0 | — |
| Department accuracy | 0.54692 | 0.64309 | −0.0962 |
| Red-flag micro-F1 | **0.37333** | 0.34667 | +0.0267 |
| Red-flag precision / recall | 0.55446 / 0.28141 | — | — |
| Exact level accuracy (non-abstained) | 0.52673 | 0.62795 | −0.1012 |
| ABSTAIN rows | 82 | 63 | +19 |
| ABSTAIN landing on truly unassessable | **82 / 82 (100%)** | — | abstain cost 0.0 |

Cost decomposition (ours): missed emergencies 40.0 (2 × 20), non-emergency
under-triage 402.0, over-triage 3,780.0, abstain 0.0. The safety-first bias is
deliberate: every remaining unit of avoidable error sits on the over-triage
side (capped at 4 per case), never on missed emergencies.

Confusion (true → pred highlights): true L1 → 18/18 predicted 1–2; true L2 →
141/164 at 1–2 plus 3 ABSTAIN (recall-safe), with only 2 cases leaking to 3–4.

## 3. Per-task model selection (same validation protocol)

- **Triage level (5-class)** — candidates LogisticRegression vs RandomForest
  with emergency-weighted class weights; chosen by safety-weighted composite
  (`0.6*safety + 0.2*recall`), not accuracy:
  RandomForest composite **0.35429** (safety 0.27137, emergency recall 0.95732,
  exact accuracy 0.51716) vs LogisticRegression 0.05190. RF selected.
- **Department (12-class, level 3–5 rows only)** — RandomForest accuracy
  **0.83838** vs LogisticRegression 0.71044 (Emergency/Casualty never enters
  training: safety-fixed emergencies always route there).
- **Red flags (30 labels)** — pure ML (MultiOutput LR, per-flag thresholds
  tuned on train) reaches only micro-F1 **0.01101** (P 0.00555 / R 0.66834):
  label prevalence is 0.01–0.61%. The shipped pipeline therefore uses
  primer-derived keyword rules as the primary detector with the ML scores as a
  secondary signal, yielding pipeline red-flag micro-F1 **0.37333**.
- **Assessability (binary)** — RandomForest F1 on the non-assessable class
  **0.72566** (class-level P 0.57 / R 1.00; overall accuracy 0.99). ML output
  is gated by the primer's ≤1-usable-vital condition, which removed all false
  abstains on validation (abstain cost 0.0).

## 4. Remaining known weaknesses

1. **Two residual missed emergencies** on validation (`OPD-3M62JEA7`,
   `OPD-GROY98UA`): both present as plain fever/cough narratives with
   non-critical recorded vitals and carry no ground-truth red flag; they are
   indistinguishable from benign viral-illness text under the current feature
   set. Candidate mitigations: richer symptom-negation context features and a
   low-confidence nurse-review lane rather than silent level-3/4 output.
2. **Over-triage mass** (1,790 cases, cost 3,780): driven by the deliberate
   safety bias of recorded-vital escalation and emergency-weighted classes.
   Nurse overrides in the live application are the intended correction path.
3. **Department accuracy trade-off** (0.547 vs baseline 0.643): emergencies we
   correctly catch are scored against `Emergency/Casualty`, while the
   baseline's under-triage leaves specialty labels in place; the −0.096 here is
   the visible cost of the +0.457 emergency-recall gain.
4. **Red-flag recall** is 0.28 overall: rare-flag phrases outside the curated
   multilingual keyword lists remain undetected; the ML secondary path alone
   cannot close this at current label counts.

## 5. Submission artefact (test window, hidden labels)

`submission/H1_predictions.csv` — 8,872 rows, exactly one per test visit id,
columns `visit_id, triage_level, department, red_flags, confidence`;
machine-validated: 0 invalid levels, 0 invalid departments (evaluator's own
`DEPARTMENTS`), 0 unknown red-flag codes (evaluator's own `RED_FLAG_CODES`),
0 out-of-range confidences, and it passes the organizer loader
(`evaluate.load_submission`) with no format errors.

Distribution: L1 46 · L2 3,865 · L3 585 · L4 2,621 · L5 1,575 · ABSTAIN 180.

## 6. Reproducing every number

From `teamID_H1/FULL_CODE`:

```
py -3 -m data_analysis.data_inspection     # dataset facts
py -3 -m ml.train_triage                   # selection table, section 3
py -3 -m ml.train_department
py -3 -m ml.train_red_flags                # ML-only micro-F1, section 3
py -3 -m ml.train_assessability
py -3 -m ml.evaluate_models                # section 2 tables (uses evaluate.py)
py -3 -m ml.predict --input ../data/intake_test.csv \
                    --out ../submission/H1_predictions.csv
py -3 -m pytest tests -q                   # 92 tests incl. submission contract
```
