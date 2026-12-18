# MediPriority — AI-Powered OPD Triage Assistant

**TalentAP Mega Hackathon 2026 · Problem HC-01 · Team ID: H1**

> **Clinician-assisting prototype** trained on synthetic data only.
> Nurses and doctors retain full clinical responsibility for every decision.
> Hard-coded safety rules cannot be overridden by the model or the application.

---

## The Problem

Chandrapuri District Hospital's OPD sees **~800 walk-in patients per day** with only **2 doctors** working a first-come-first-served queue. A nurse has **30 seconds** to triage each patient.

The result: a patient with chest pain waits behind 40 people with mild fevers.
Under the current FCFS system, Level-1 (resuscitation) patients wait a **mean of 33.6 minutes** before seeing a doctor.

---

## Our Solution

**MediPriority** is a full-stack, safety-first AI triage assistant that:

| Component | What it does |
|---|---|
| **Safety Engine** | Hard-coded vital-sign rules (primer Section 8) run *before* any ML — SpO2 < 85%, SBP shock thresholds, paediatric PALS limits, compound SpO2 + respiratory distress escalation |
| **4 ML Models** | Triage level (1–5), department routing (12 specialties), red-flag detection (30 codes), assessability prediction |
| **ABSTAIN** | Genuinely unassessable cases go to a separate nurse lane — never silently scored as Level 5 |
| **Nurse Dashboard** | Full audit trail — accept, override, escalate, reassess with provenance and safety warnings |
| **Priority Queue** | Clinical urgency first, FIFO within levels, real-time reassessment alerts, doctor availability management |
| **Voice Input** | Nurse speaks the complaint in Hindi/English — transcribed automatically (browser Web Speech API, no API key) |

---

## Results

### Prediction Quality (official `evaluate.py` scorer, time-based validation split)

| Metric | MediPriority | Organizer Baseline | Delta |
|---|---|---|---|
| **Primary Score** | **0.6162** | 0.4503 | **+0.166** |
| **Emergency Recall** | **98.78%** (162/164) | 53.05% | +45.7 pp |
| **Missed Emergencies** | **2** | 77 | −75 |
| Department Accuracy | 82.8% | 64.3% | +18.5 pp |
| Red-Flag Micro-F1 | 0.373 | 0.347 | +0.027 |
| Abstain Precision | **82/82** unassessable caught | — | Abstain cost: 0.0 |

### Queue Simulation (30,327 visits, arrival_log.csv)

Simulated FCFS exactly matches the recorded log — validating the simulator.
Under priority ordering:

| Level | FCFS Mean Wait | Priority Mean Wait | Change |
|---|---|---|---|
| Level 1 (Resuscitation) | 33.6 min | **0.26 min** | **−33.3 min** |
| Level 2 (Emergent) | 38.6 min | **0.50 min** | **−38.1 min** |
| Level 3 (Urgent) | 34.6 min | **0.53 min** | **−34.1 min** |
| Level 4 (Less Urgent) | 36.0 min | 13.4 min | −22.6 min |

Reassessment alerts: **4,782 → 1,403**. Overall mean wait unchanged — urgency-first re-orders waits, it does not create capacity.

---

## Live Demo

| URL | Description |
|---|---|
| **Frontend** | `https://medipriority-frontend1-po1i.onrender.com` |
| **Backend API** | `https://medipriority-backend1-76zo.onrender.com/docs` |

> Note: Render free tier sleeps after 15 minutes. First request may take ~30s to wake up.

---

## Project Structure

```
teamID_H1/
├── README.md
├── submission/
│   └── H1_predictions.csv        ← 8,872-row test predictions (format verified)
├── FULL_CODE/
│   ├── data_analysis/            ← EDA + data inspection (8 figures)
│   ├── preprocessing/            ← Vital cleaning, TF-IDF, feature engineering
│   ├── safety_engine/            ← Primer-exact escalation rules + abstain logic
│   ├── ml/                       ← 4 model trainers + unified predict pipeline
│   ├── database/                 ← PostgreSQL schema (6 tables) + SQLAlchemy
│   ├── backend/                  ← FastAPI (5 route modules, 26 smoke tests)
│   ├── frontend/                 ← React + TypeScript + Framer Motion + Recharts
│   ├── simulation/               ← FCFS vs priority queue simulation
│   ├── tests/                    ← 93 pytest tests (4 suites)
│   ├── models/                   ← Trained joblib artefacts
│   └── docs/                     ← Architecture, ER diagram, safety + eval reports
├── .gitignore
└── LICENSE
```

---

## Quickstart (Local)

**Prerequisites:** Python 3.10+, Node 18+

```bash
# 1. Install Python dependencies
cd FULL_CODE
pip install -r requirements.txt

# 2. Train models (or use pre-trained artefacts in FULL_CODE/models/)
py -3 -m ml.train_triage
py -3 -m ml.train_department
py -3 -m ml.train_red_flags
py -3 -m ml.train_assessability

# 3. Generate test submission
py -3 -m ml.predict --input ../data/intake_test.csv \
                    --out ../submission/H1_predictions.csv

# 4. Evaluate against baseline
py -3 -m ml.evaluate_models

# 5. Run all tests (93 checks)
py -3 -m pytest tests -q

# 6. Start the application
py -3 -m uvicorn backend.main:app --port 8000      # Terminal 1 — backend
cd frontend && npm install && npm run dev            # Terminal 2 — frontend → :5173
```

**Database:** Set `DATABASE_URL` in `FULL_CODE/backend/.env` to connect to PostgreSQL (Neon, Supabase, or local). Without it, the app uses a local SQLite file automatically.

---

## Technical Stack

| Layer | Technology |
|---|---|
| **ML** | Python, scikit-learn, RandomForest, TF-IDF (char + word n-grams), joblib |
| **NLP** | Multilingual TF-IDF handling Hindi, English, Hinglish, Devanagari, transliterated scripts |
| **Safety Engine** | Pure Python, primer thresholds verbatim — SpO2, BP, HR, temp, PALS |
| **Backend** | FastAPI, SQLAlchemy, PostgreSQL (Neon) / SQLite fallback |
| **Frontend** | React 18, TypeScript, Vite, Framer Motion, Recharts |
| **Testing** | pytest (93 tests), FastAPI TestClient, SQLite in-memory |
| **Deployment** | Render (backend Web Service + frontend Static Site), Neon PostgreSQL |

---

## Safety Design

```
Patient arrives
      ↓
[1] Vital plausibility checks (°F→°C, BP 0=missing, SpO2 999=invalid)
      ↓
[2] Safety engine — primer-exact rules, runs BEFORE any ML
    • SpO2 < 85% → Level 1 (immediate)
    • SpO2 85–89% + respiratory distress → Level 1 (compound rule)
    • SpO2 < 92% → Level 2
    • SBP < 80 (adult) → Level 1
    • Paediatric PALS hypotension → Level 1
    • HR danger bands (5 age-banded thresholds) → Level 1 or 2
    • Pregnancy BP ≥ 160/110 → Level 2
      ↓
[3] ABSTAIN rule — uninformative text AND ≤1 usable vital → nurse lane
      ↓
[4] ML triage model → level 1–5
      ↓
[5] Keyword red-flag detection → any flag forces at least Level 2
      ↓
[6] Department ML (level 3–5 only)
      ↓
[7] Nurse reviews — accept / override / escalate / reassess
    Backend refuses to lower a safety-engine-forced Level 1/2 (HTTP 409)
```

---

## Key Design Decisions

**Why not pure ML?** The 20× missed-emergency penalty makes safety rules non-negotiable. ML runs only on cases the safety engine passes through.

**Why ABSTAIN?** Primer Section 7: genuinely unassessable cases must not be guessed. ABSTAIN costs 0 on true emergencies and 1.5 on assessable non-emergencies — far better than a random guess.

**Why TF-IDF?** The complaints span 6+ languages/scripts including Hinglish transliteration. Character n-grams (2–5) handle spelling variants and mixed scripts without a multilingual embedding model.

**Why over-triage?** The model deliberately biases toward over-triage (capped at 4 cost units per case) to protect against missed emergencies (20 cost units). The nurse dashboard is the correction path.

---

## Limitations

- Synthetic data only — no real-world clinical validation
- Two validation emergencies remain catchable only by human judgment
- Multilingual coverage is keyword/TF-IDF based (no embeddings)
- Queue simulation is a model under documented assumptions — not clinical evidence
- Voice input requires Chrome/Edge (Web Speech API)

---

## Team

**Team HC-01** · TalentAP Mega Hackathon 2026 · Chandrapuri District Hospital (fictional)
