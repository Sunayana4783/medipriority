-- ============================================================================
-- HC-01 OPD Triage Assistant — PostgreSQL schema
-- ============================================================================
-- Application database for the staff-facing intake + triage + queue system.
--
-- IMPORTANT DISTINCTION:
--   * "Original dataset fields" mirror the organizer's CSV columns exactly
--     (used to bulk-load synthetic visits for demo/simulation).
--   * "Application-specific fields" exist only in the live application
--     (nurse reviews, queue state, doctor availability).
--   This schema is the APPLICATION database. It is NOT the organizer's
--   submission CSV format (that lives in submission/H1_predictions.csv).
--
-- Conventions:
--   * snake_case identifiers, singular table names
--   * uuid primary keys for application-generated entities
--   * visit_id TEXT primary key for dataset-loaded visits (matches CSV ids)
--   * TIMESTAMPTZ everywhere timestamps appear
--   * ON DELETE CASCADE from visits -> children
-- ============================================================================

BEGIN;

-- ----------------------------------------------------------------------------
-- doctors — staff roster and live availability state
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS doctors (
    doctor_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    full_name       TEXT        NOT NULL,
    specialty       TEXT,                          -- e.g. 'General Medicine'
    -- Application-specific availability state:
    -- 'available' | 'in_consultation' | 'emergency_response' | 'unavailable'
    status          TEXT        NOT NULL DEFAULT 'unavailable',
    current_visit_id TEXT,                        -- visit being consulted (nullable)
    status_updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT doctors_status_chk CHECK (
        status IN ('available', 'in_consultation', 'emergency_response', 'unavailable')
    )
);

-- ----------------------------------------------------------------------------
-- visits — one row per patient encounter (dataset fields + app fields)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS visits (
    visit_id        TEXT        PRIMARY KEY,        -- e.g. 'OPD-24SYHTX5' (from dataset) or generated
    -- ---- original dataset fields ----
    arrival_ts      TIMESTAMPTZ NOT NULL,
    age_years       INTEGER,
    age_months      INTEGER,                         -- populated only for infants
    sex             TEXT,                           -- 'M' | 'F' | 'Other'
    pregnant        TEXT,                           -- 'Y' | 'N' | 'unknown' | '' (blank)
    arrival_mode    TEXT,                           -- walk-in | brought by family | ambulance-referred
    chief_complaint TEXT,
    known_conditions TEXT,
    current_medications TEXT,
    source          TEXT        NOT NULL DEFAULT 'manual',   -- 'train' | 'test' | 'manual'
    -- ---- application-specific fields ----
    status          TEXT        NOT NULL DEFAULT 'waiting',
        -- 'waiting' | 'in_consultation' | 'completed' | 'needs_nurse_assessment'
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT visits_status_chk CHECK (
        status IN ('waiting', 'in_consultation', 'completed', 'needs_nurse_assessment')
    ),
    CONSTRAINT visits_sex_chk CHECK (sex IN ('M', 'F', 'Other') OR sex IS NULL),
    CONSTRAINT visits_preg_chk CHECK (pregnant IN ('Y', 'N', 'unknown', '') OR pregnant IS NULL)
);

CREATE INDEX IF NOT EXISTS idx_visits_arrival_ts ON visits (arrival_ts);
CREATE INDEX IF NOT EXISTS idx_visits_status     ON visits (status);

-- ----------------------------------------------------------------------------
-- vitals — recorded measurements, one row per measurement set per visit
-- ----------------------------------------------------------------------------
-- A separate table so that reassessments add NEW rows rather than overwrite
-- history. recorded_* columns keep the RAW entered values (for audit and for
-- the data-quality warnings shown to nurses); the app computes cleaned values
-- on the fly via the safety engine.
CREATE TABLE IF NOT EXISTS vitals (
    vitals_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    visit_id        TEXT        NOT NULL REFERENCES visits(visit_id) ON DELETE CASCADE,
    -- ---- recorded values (nullable: missing stays NULL, never faked) ----
    bp_systolic     NUMERIC(5, 1),                  -- mmHg; NULL when 'not measured' (0/0 in CSV)
    bp_diastolic    NUMERIC(5, 1),
    pulse_bpm       NUMERIC(5, 1),                  -- /min
    temp_c          NUMERIC(4, 1),                   -- deg C as entered (F values possible; app converts)
    spo2_pct        NUMERIC(4, 1),                  -- %
    measured_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    entered_by      TEXT        NOT NULL DEFAULT 'staff',   -- staff | nurse | system
    is_reassessment BOOLEAN     NOT NULL DEFAULT FALSE,
    CONSTRAINT vitals_bp_plaus_chk CHECK (
        (bp_systolic IS NULL AND bp_diastolic IS NULL)
        OR (bp_systolic >= 0 AND bp_systolic <= 999
            AND bp_diastolic >= 0 AND bp_diastolic <= 999)
    )
);

CREATE INDEX IF NOT EXISTS idx_vitals_visit    ON vitals (visit_id);
CREATE INDEX IF NOT EXISTS idx_vitals_measured ON vitals (measured_at);

-- ----------------------------------------------------------------------------
-- triage_predictions — model/safety output, one row per prediction run
-- ----------------------------------------------------------------------------
-- Every prediction (initial or post-reassessment) is appended here so the
-- nurse dashboard can show what the system recommended at each point in time,
-- and which component produced the decision.
CREATE TABLE IF NOT EXISTS triage_predictions (
    prediction_id   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    visit_id        TEXT        NOT NULL REFERENCES visits(visit_id) ON DELETE CASCADE,
    triage_level    SMALLINT    NOT NULL,             -- 1..5
    department      TEXT        NOT NULL,             -- canonical department name
    red_flags       TEXT,                             -- ';' separated RF_ codes, may be NULL/''
    confidence      NUMERIC(4, 3),                   -- 0.000..1.000
    decided_by      TEXT        NOT NULL,             -- 'safety_engine' | 'ml_model' | 'abstain_rule'
    safety_reason   TEXT,                             -- escalation reason string (audit trail)
    data_warnings   TEXT,                             -- ';' separated vital-plausibility warnings
    is_abstain      BOOLEAN     NOT NULL DEFAULT FALSE,
    is_emergency    BOOLEAN     NOT NULL DEFAULT FALSE,   -- level in (1,2)
    model_version   TEXT,                             -- free-text artefact tag
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT triage_level_chk CHECK (triage_level BETWEEN 1 AND 5),
    CONSTRAINT confidence_range_chk CHECK (
        confidence IS NULL OR (confidence >= 0 AND confidence <= 1)
    )
);

CREATE INDEX IF NOT EXISTS idx_pred_visit  ON triage_predictions (visit_id);
CREATE INDEX IF NOT EXISTS idx_pred_latest ON triage_predictions (visit_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- nurse_reviews — human-in-the-loop decisions on predictions
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS nurse_reviews (
    review_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    visit_id        TEXT        NOT NULL REFERENCES visits(visit_id) ON DELETE CASCADE,
    prediction_id   UUID        REFERENCES triage_predictions(prediction_id) ON DELETE SET NULL,
    action          TEXT        NOT NULL,
        -- 'accept' | 'override' | 'reassess' | 'escalate' | 'note'
    -- ---- override fields (only meaningful for action='override'/'escalate') ----
    overridden_level    SMALLINT,                     -- nurse-set final level 1..5 or NULL
    overridden_department TEXT,
    overridden_red_flags TEXT,                        -- ';' separated codes
    review_notes    TEXT,                              -- free text from the nurse
    reviewed_by     TEXT        NOT NULL,              -- staff username/id
    reviewed_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT review_action_chk CHECK (
        action IN ('accept', 'override', 'reassess', 'escalate', 'note')
    ),
    CONSTRAINT review_level_chk CHECK (
        overridden_level IS NULL OR overridden_level BETWEEN 1 AND 5
    )
);

CREATE INDEX IF NOT EXISTS idx_reviews_visit ON nurse_reviews (visit_id);
CREATE INDEX IF NOT EXISTS idx_reviews_time  ON nurse_reviews (reviewed_at DESC);

-- ----------------------------------------------------------------------------
-- queue_records — one row per visit's current queue position/state
-- ----------------------------------------------------------------------------
-- Current-state table (not an event log): each visit holds exactly one live
-- queue record; completion/cancellation ends it. Waiting-time monitoring and
-- reassessment alerts are computed from enqueued_at vs now().
CREATE TABLE IF NOT EXISTS queue_records (
    queue_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    visit_id        TEXT        NOT NULL UNIQUE REFERENCES visits(visit_id) ON DELETE CASCADE,
    priority_level  SMALLINT    NOT NULL,             -- effective level used for ordering
    sub_queue       TEXT        NOT NULL DEFAULT 'main',
        -- 'main' | 'needs_nurse_assessment' (ABSTAIN lane)
    enqueued_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    position_token  INTEGER,                          -- FIFO token within same priority
    assigned_doctor_id UUID     REFERENCES doctors(doctor_id) ON DELETE SET NULL,
    state           TEXT        NOT NULL DEFAULT 'waiting',
        -- 'waiting' | 'assigned' | 'in_consultation' | 'completed' | 'removed'
    reassessment_alert_at TIMESTAMPTZ,                 -- set when wait exceeds level threshold
    dequeued_at     TIMESTAMPTZ,
    CONSTRAINT queue_level_chk CHECK (priority_level BETWEEN 1 AND 5),
    CONSTRAINT queue_state_chk CHECK (
        state IN ('waiting', 'assigned', 'in_consultation', 'completed', 'removed')
    ),
    CONSTRAINT queue_subqueue_chk CHECK (
        sub_queue IN ('main', 'needs_nurse_assessment')
    )
);

CREATE INDEX IF NOT EXISTS idx_queue_order
    ON queue_records (sub_queue, priority_level, enqueued_at);
CREATE INDEX IF NOT EXISTS idx_queue_state ON queue_records (state);

COMMIT;

-- ============================================================================
-- ER DIAGRAM (textual)
-- ============================================================================
--  doctors 1 ──── * queue_records.assigned_doctor_id   (which doctor holds the slot)
--  visits   1 ──── * vitals                          (measurement sets / reassessments)
--  visits   1 ──── * triage_predictions               (prediction history)
--  visits   1 ──── * nurse_reviews                    (review/override history)
--  visits   1 ──── 1 queue_records                    (current queue state, UNIQUE visit_id)
--  triage_predictions 1 ──── * nurse_reviews.prediction_id (which prediction was reviewed)
--
--         +-----------+          +------------------+
--         |  doctors  |          |     visits       |
--         +-----------+          +------------------+
--         | doctor_id |<---------| visit_id (PK)    |
--         | status    |  assigned | arrival_ts       |
--         +-----------+          | age_years/months |
--                                | sex/pregnant     |
--   +---------------------+      | chief_complaint  |
--   | queue_records       |      +------------------+
--   +---------------------+             |  1
--   | queue_id (PK)       |      +-----------------+      +------------------+
--   | visit_id (UNIQUE)---+----->|      *          |----->| triage_predictions|
--   | priority_level      |      |                 |      +------------------+
--   | sub_queue           |      +-----------------+      | prediction_id PK |
--   | enqueued_at         |                               | triage_level     |
--   | state               |                               | department       |
--   | reassessment_alert  |                               | red_flags        |
--   +---------------------+                               | confidence        |
--                                                         +------------------+
--                                                                | 1
--                                                         +---------------------+
--                                                         | nurse_reviews       |
--                                                         +---------------------+
--                                                         | review_id PK        |
--                                                         | visit_id --> visits |
--                                                         | prediction_id opt.  |
--                                                         | action / notes      |
--                                                         +---------------------+
-- ============================================================================
