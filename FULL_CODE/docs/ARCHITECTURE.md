# HC-01 System Architecture

> Synthetic-data decision-support prototype. The nurse remains the final clinical authority.

## 1. Component diagram (Mermaid)

```mermaid
flowchart LR
  subgraph FE["React + TypeScript frontend (Vite)"]
    UI1[IntakeForm]
    UI2[NurseDashboard]
    UI3[QueueView]
    UI4[DoctorPanel]
  end

  subgraph BE["FastAPI backend"]
    R1[patient_routes /api/intake /api/visits]
    R2[prediction_routes /api/predict /api/predictions]
    R3[nurse_review /api/reviews]
    R4[queue_manager /api/queue /api/queue/call-next /api/doctors]
  end

  subgraph SE["Safety engine (hard-coded, primer-exact)"]
    S1[safety_checks: plausibility + cleaning]
    S2[escalation_rules: Level-1/2 vital thresholds]
    S3[abstain: primer Section 7 rule]
  end

  subgraph ML["ML layer (scikit-learn, joblib artefacts)"]
    M1[triage level RandomForest]
    M2[department RandomForest]
    M3[red-flag MultiOutput LR + thresholds]
    M4[assessability RandomForest]
    M5[TF-IDF word+char vectorisers]
  end

  subgraph OFF["Offline pipeline"]
    E1[EDA / data_analysis]
    E2[preprocessing + feature engineering]
    E3[train_triage / train_department / train_red_flags / train_assessability]
    E4[predict -> submission CSV]
    E5[evaluate_models vs organizer evaluate.py]
    E6[simulation: FCFS vs priority]
  end

  DB[(PostgreSQL / SQLite dev)]
  CSV[["submission/H1_predictions.csv"]]

  UI1 & UI2 & UI3 & UI4 -->|REST /api| BE
  R1 --> S1 --> S2 --> S3
  R1 --> R2 --> M5 --> M1 & M2 & M3 & M4
  R1 & R2 & R3 & R4 --> DB
  E3 --> M1 & M2 & M3 & M4
  E4 --> CSV
  E5 -->|official scorer| CSV
```

## 2. Decision pipeline (strict order)

```
intake row (staff-entered)
   |
   v
[1] safety_checks.clean          -> cleaned vitals + missing/invalid flags + n_usable
   |
   v
[2] escalation_rules (Step A/B)  -> forced Level 1 or 2?  == yes ==> level fixed,
   |                                 department = Emergency/Casualty, ML bypassed
   v no
[3] abstain rule (Section 7)     -> uninformative text AND <=1 usable vital?
   |                             == yes ==> ABSTAIN (nurse-assessment lane)
   v no
[4] assessability ML             -> predicts non-assessable AND still <=1 usable vital?
   |                             == yes ==> ABSTAIN (ML-supported, same rule gate)
   v no
[5] triage ML (RandomForest)     -> predicted level 1..5 + confidence
   |
   v
[6] keyword red-flag detection   -> any flag detected while level > 2?
   |                             == yes ==> escalate to Level 2 + Emergency dept
   v                                 (primer: any red flag => at least Level 2)
[7] department ML                -> level 3..5 routing; <12y medical -> Paediatrics
```

Safety contract: steps [2] and [6] are hard overrides; no model output can
lower a safety-forced Level 1/2 (also enforced by the backend review guard).

## 3. Request flow (live application)

1. Nurse/staff submits intake (`POST /api/intake`) — validation flags missing
   fields; implausible numeric vitals pass through and are reported as warnings.
2. Backend persists `visits` + `vitals`, runs the decision pipeline, stores a
   `triage_predictions` row (provenance `decided_by`, safety reason, warnings).
3. `queue_records` row is created: main lane, or the separate
   `needs_nurse_assessment` lane for ABSTAIN.
4. Nurse reviews (`POST /api/reviews`): accept / override / escalate /
   reassess (+ fresh vitals row) / note; override updates queue priority;
   lowering a safety-forced emergency is refused (HTTP 409).
5. Doctor panel toggles availability states; `call-next` assigns the
   highest-priority waiting patient, refuses to interrupt ongoing
   consultations, and surfaces capacity alerts when urgent demand exceeds
   available doctors.

## 4. Technology map

| Layer | Choice | Why |
|---|---|---|
| Text features | TF-IDF word (1–2) + char_wb (2–5) n-grams | transliteration/spelling robust across Hindi/Bengali/Telugu/Tamil/Devanagari |
| Triage model | RandomForest, emergency-weighted classes | best safety-weighted composite vs Logistic Regression |
| Department model | RandomForest on level 3–5 rows | emergencies bypass routing (always Emergency/Casualty) |
| Red flags | keyword rules primary + MultiOutput LR calibrated secondary | 30 labels at 0.01–0.6% prevalence defeat pure ML (ML micro-F1 0.011 vs pipeline F1 0.373) |
| Assessability | RandomForest + primer vital-count gate | 100% recall on truly-unassessable cases; gate stops false abstains |
| Safety engine | pure-Python rules, primer thresholds verbatim | auditable, deterministic, model-independent |
| Storage | PostgreSQL (SQLite fallback) | transactional reviews, indexed priority-then-FIFO queue ordering |
| API | FastAPI | typed schemas, validation, TestClient-backed tests |

## 5. Repository layout

```
teamID_H1/
├── README.md
├── submission/H1_predictions.csv     # organizer-format test predictions (8,872 rows)
├── FULL_CODE/
│   ├── data_analysis/               # inspection + EDA (+figures/)
│   ├── preprocessing/               # clean_data, text_preprocessing, feature_engineering
│   ├── safety_engine/               # escalation_rules, abstain, safety_checks
│   ├── ml/                          # train_* (4 tasks), evaluate_models, predict
│   ├── database/                    # schema.sql + SQLAlchemy models
│   ├── backend/                     # FastAPI app, routes, dependencies, smoke_test
│   ├── frontend/                    # React/TS + Vite app (Recharts)
│   ├── simulation/                  # queue_simulation, compare_fcfs (+outputs)
│   ├── tests/                       # pytest suites (92 tests)
│   ├── models/                      # joblib artefacts + result JSONs
│   └── docs/                        # this documentation set
├── .gitignore
└── LICENSE
```
