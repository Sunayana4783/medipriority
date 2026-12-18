# HC-01 — Safety-First AI-Powered OPD Triage Assistant

**TalentAP Mega Hackathon 2026 · Problem HC-01 (teamID_H1)**

> ⚠️ **Scope statement.** Clinician-assisting decision-support prototype trained
> and evaluated on the organizer's *synthetic* dataset. No clinical validation
> is claimed, and nothing here may be used to triage real patients. Nurses and
> doctors remain responsible for every final clinical decision; hard-coded
> safety rules cannot be lowered by the model or the application.

---

## 1. The problem

Chandrapuri District Hospital's OPD receives ~800 walk-ins per day with two
doctors and a first-come-first-served queue. The recorded arrival log shows
Level-1 (resuscitation) patients waiting a **mean 33.6 minutes (max 148)**
while routine cases are seen earlier; nurses have roughly 30 seconds per
patient at registration.

## 2. What the system does

1. **Staff-based intake** — a nurse/clerk enters demographics, vitals and the
   free-text complaint (multilingual). Missing fields are reported, implausible
   numeric entries (pulse 1544, SpO2 999, °F-in-°C) are flagged, never silently
   corrected.
2. **Safety engine first** — hard-coded, primer-exact rules force Level 1/2 on
   critical recorded vitals (SpO2 <85/92%, SBP <80/≤90/≥220, paediatric PALS
   limits, age-banded heart rates, infant fever, pregnancy ≥160/110) and emit
   amber advisories. ML never overrides these.
3. **Four ML tasks** — triage level (RandomForest, emergency-weighted),
   department (RandomForest, 12 specialties), red flags (keyword-primary with
   a calibrated multi-label LR secondary), assessability (RandomForest gated by
   the primer's ≤1-usable-vital condition).
4. **ABSTAIN done honestly** — uninformative text AND ≤1 usable vital sends the
   patient to a separate nurse-assessment lane; ABSTAIN is never Level 5 and
   never blocks a safety-forced emergency.
5. **Nurse dashboard** — recommendation cards with provenance
   (`safety_engine` / `ml_model` / `abstain_rule`), reasons, red flags,
   confidence, data warnings, queue position, and accept / override /
   escalate / reassess actions with notes and full audit history. Lowering a
   safety-forced emergency is refused by the backend.
6. **Priority queue management** — clinical urgency first, FIFO within a level,
   wait-time monitoring and reassessment alerts (waiting alone never changes
   priority; only a named nurse action does), doctor availability states,
   call-next that never interrupts consultations, and explicit capacity alerts
   when urgent demand exceeds available doctors.

## 3. Verified results (all numbers from executed runs)

### Prediction quality — organizer's `evaluate.py`, time-based validation split
(4,291 held-out-latest rows; 164 true emergencies)

| Metric | This system | Organizer baseline | Δ |
|---|---|---|---|
| Primary score | **0.4878** | 0.4503 | **+0.0375** |
| Emergency recall | **98.78%** | 53.05% | +45.7 pp |
| Missed emergencies | **2** | 77 | −75 |
| Red-flag micro-F1 | **0.3733** | 0.3467 | +0.0267 |
| Department accuracy | 0.5469 | 0.6431 | −0.0962 (cost of the recall gain) |
| Abstain precision | **82/82 on truly unassessable** | — | abstain cost 0.0 |

### Queue simulation — recorded FCFS vs priority ordering (30,327 visits)

Simulated FCFS reproduces the recorded FCFS waits **exactly** (mean 36.14,
max 151.73 min; per-level means identical to 0.01 min) — validating the
simulator before comparing policies. Priority ordering then delivers:
Level-1 mean wait **33.60 → 0.26 min**, Level-2 **38.65 → 0.50 min** (100%
inside its 15-min target), reassessment alerts **4,782 → 1,403**, with the
overall mean wait unchanged (finite capacity re-orders waits, it does not
create them).

Full details, assumptions and limitations:
`FULL_CODE/docs/MODEL_EVALUATION_REPORT.md`, `FULL_CODE/docs/SAFETY_REPORT.md`,
`FULL_CODE/docs/QUEUE_SIMULATION_REPORT.md`.

## 4. Repository layout (organizer-mandated top level)

```
teamID_H1/
├── README.md                        ← this file
├── submission/
│   └── H1_predictions.csv            ← 8,872-row organizer-format predictions
├── FULL_CODE/
│   ├── data_analysis/               ← inspection + EDA (+ figures/)
│   ├── preprocessing/               ← vital cleaning, text TF-IDF, features
│   ├── safety_engine/               ← escalation_rules, abstain, safety_checks
│   ├── ml/                          ← train_triage/department/red_flags/
│   │                                  assessability, evaluate_models, predict
│   ├── database/                     ← schema.sql + SQLAlchemy models
│   ├── backend/                      ← FastAPI app, routes, smoke_test
│   ├── frontend/                     ← React + TypeScript + Vite + Recharts
│   ├── simulation/                   ← queue_simulation, compare_fcfs (+ JSON/PNG)
│   ├── tests/                        ← 92 pytest checks (4 suites)
│   ├── models/                       ← joblib artefacts + result JSONs
│   ├── docs/                         ← architecture, ER, model/safety/queue
│   │                                  reports, demo script
│   ├── conftest.py · requirements.txt
├── .gitignore
└── LICENSE
```

Documentation index: `FULL_CODE/docs/ARCHITECTURE.md` (system + decision-flow
diagrams), `FULL_CODE/docs/ER_DIAGRAM.md` (6-table schema),
`FULL_CODE/docs/MODEL_EVALUATION_REPORT.md`, `FULL_CODE/docs/SAFETY_REPORT.md`,
`FULL_CODE/docs/QUEUE_SIMULATION_REPORT.md`, `FULL_CODE/docs/DEMO_SCRIPT.md`.

## 5. Quickstart

Prerequisites: Python 3.10+; Node 18+ for the UI; PostgreSQL optional
(SQLite fallback). Original organizer datasets are expected at `../data`
relative to `FULL_CODE` (train/test/labels/arrival log/primer/reference CSVs).

```bash
cd FULL_CODE
pip install -r requirements.txt

# ML pipeline (artefacts already shipped under FULL_CODE/models/)
py -3 -m ml.train_triage && py -3 -m ml.train_department
py -3 -m ml.train_red_flags && py -3 -m ml.train_assessability

# Official-scored validation + submission CSV
py -3 -m ml.evaluate_models
py -3 -m ml.predict --input ../data/intake_test.csv \
                    --out ../submission/H1_predictions.csv

# Queue simulation + comparison artefacts
py -3 -m simulation.queue_simulation
py -3 -m simulation.compare_fcfs

# Tests (92) and headless demo scenarios
py -3 -m pytest tests -q
py -3 -m backend.smoke_test

# Live app
py -3 -m uvicorn backend.main:app --port 8000     # terminal 1
cd frontend && npm install && npm run dev           # terminal 2 → :5173
```

Database: `FULL_CODE/database/schema.sql` (PostgreSQL). Point
`DATABASE_URL` at your instance; unset, the app uses a local SQLite file with
foreign-key enforcement matching Postgres cascade semantics.

## 6. Safety design in one paragraph

Rules run before models; critical recorded vitals force Level 1/2 with
Emergency/Casualty routing regardless of any prediction; detected red-flag
symptoms force at least Level 2; ABSTAIN follows the primer's two-condition
rule and feeds a nurse lane; amber vitals advise but do not promote; the
backend refuses to lower a safety-forced emergency; reassessment alerts never
reorder priority on their own. Everything the staff sees carries provenance,
reasons and data-quality warnings for auditability.

## 7. Limitations

Synthetic data only; two validation emergencies remain detectable solely by
human judgement; over-triage mass is a deliberate, capped-cost trade for
emergency recall; department accuracy trails the baseline exactly where
correctly-caught emergencies replace specialty labels; multilingual coverage
is TF-IDF/keyword-based; simulation is a queueing model under documented
assumptions, not clinical evidence.

## 8. Team

Team HC-01 · TalentAP Mega Hackathon 2026.
