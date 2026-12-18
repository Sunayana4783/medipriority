# HC-01 Database ER Diagram

PostgreSQL target schema (`FULL_CODE/database/schema.sql`); identical ORM
models in `FULL_CODE/database/database.py` (SQLite dev/test fallback with
`PRAGMA foreign_keys=ON` so cascade semantics match).

## Mermaid ER diagram

```mermaid
erDiagram
  DOCTORS ||--o{ QUEUE_RECORDS : "assigned_doctor_id"
  VISITS   ||--o{ VITALS : "has"
  VISITS   ||--o{ TRIAGE_PREDICTIONS : "has"
  VISITS   ||--o{ NURSE_REVIEWS : "has"
  VISITS   ||--o| QUEUE_RECORDS : "exactly one live record"
  TRIAGE_PREDICTIONS ||--o{ NURSE_REVIEWS : "reviewed prediction (SET NULL)"

  DOCTORS {
    uuid doctor_id PK
    text full_name
    text specialty
    text status "available | in_consultation | emergency_response | unavailable"
    text current_visit_id
    timestamptz status_updated_at
  }
  VISITS {
    text visit_id PK "dataset OPD-* or generated"
    timestamptz arrival_ts
    int age_years "dataset"
    int age_months "dataset, infants only"
    text sex "dataset"
    text pregnant "dataset Y|N|unknown|''"
    text arrival_mode "dataset"
    text chief_complaint "dataset"
    text known_conditions "dataset"
    text current_medications "dataset"
    text source "train | test | manual"
    text status "waiting | in_consultation | completed | needs_nurse_assessment"
  }
  VITALS {
    uuid vitals_id PK
    text visit_id FK
    numeric bp_systolic "raw recorded; NULL = missing"
    numeric bp_diastolic
    numeric pulse_bpm
    numeric temp_c "may hold degF; app converts"
    numeric spo2_pct
    timestamptz measured_at
    text entered_by "staff | nurse | system"
    boolean is_reassessment
  }
  TRIAGE_PREDICTIONS {
    uuid prediction_id PK
    text visit_id FK
    smallint triage_level "1..5"
    text department
    text red_flags "';'-joined RF_* codes"
    numeric confidence "0..1 CHECK"
    text decided_by "safety_engine | ml_model | abstain_rule"
    text safety_reason
    text data_warnings
    boolean is_abstain
    boolean is_emergency
    text model_version
    timestamptz created_at
  }
  NURSE_REVIEWS {
    uuid review_id PK
    text visit_id FK
    uuid prediction_id FK "ON DELETE SET NULL"
    text action "accept | override | escalate | reassess | note"
    smallint overridden_level
    text overridden_department
    text overridden_red_flags
    text review_notes
    text reviewed_by
    timestamptz reviewed_at
  }
  QUEUE_RECORDS {
    uuid queue_id PK
    text visit_id FK "UNIQUE"
    smallint priority_level "1..5"
    text sub_queue "main | needs_nurse_assessment"
    timestamptz enqueued_at
    int position_token "FIFO within priority"
    uuid assigned_doctor_id FK "SET NULL"
    text state "waiting | assigned | in_consultation | completed | removed"
    timestamptz reassessment_alert_at
    timestamptz dequeued_at
  }
```

## Key integrity rules

- `queue_records.visit_id` UNIQUE — exactly one live queue record per visit.
- Ordering index `(sub_queue, priority_level, enqueued_at)` realises
  clinical-urgency-first with FIFO inside each priority directly in SQL.
- All children of `visits` use `ON DELETE CASCADE`; `nurse_reviews.prediction_id`
  uses `SET NULL` so a review survives its prediction row being purged.
- CHECK constraints pin: triage levels 1–5, doctor status vocabulary,
  visit/review action vocabularies, queue lane/state vocabularies,
  confidence within [0,1].
- Dataset columns mirror the organizer's intake CSVs exactly; `source`,
  statuses, provenance, review and queue fields are application-only.
- Vital values are stored RAW (missing stays NULL, implausible entries are kept
  and flagged) — cleaning/warnings are computed by the safety engine on read,
  never silently rewritten in the database.

The application database is entirely distinct from the organizer's submission
CSV format (`submission/H1_predictions.csv`).
