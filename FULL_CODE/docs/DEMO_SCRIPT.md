# HC-01 Demonstration Script (10–12 minutes)

Run from `teamID_H1/FULL_CODE`:

```
# Terminal 1 — API
py -3 -m uvicorn backend.main:app --port 8000
# Terminal 2 — UI
cd frontend ; npm run dev      # http://localhost:5173
```

Automated fallback for every scenario below:
`py -3 -m backend.smoke_test` (26 checks) and `py -3 -m pytest tests -q`
(92 checks) reproduce the same behaviours headlessly.

| # | Beat (time) | Show | Expected, previously verified result |
|---|---|---|---|
| 1 | 0:00 | **Problem** | 800 daily walk-ins, two doctors, FCFS: recorded log shows Level-1 patients waiting a mean 33.6 min (max 148) while routine cases go first. |
| 2 | 1:00 | **Intake (staff-based)** | Intake tab, enter adult male, complaint “seene mein dard, pasli chal rahi hai”, vitals SpO2 83. |
| 3 | 1:45 | **Safety engine fires** | Recommendation card: **Level 1**, Emergency/Casualty, decided_by **safety_engine**, reason “SpO2 83% <85%”; ML is bypassed. |
| 4 | 2:30 | **Data-quality path** | Second intake with pulse 1544, temp 391, SpO2 999 — accepted but flagged: three warnings “out of plausible range — treated as missing”; no silent correction. |
| 5 | 3:15 | **ABSTAIN ≠ Level 5** | Third intake with complaint “-” and no vitals → **ABSTAIN**, empty department, routed to the *Needs Nurse Assessment* lane on the Queue tab. |
| 6 | 4:00 | **Nurse review loop** | Dashboard tab: load the ABSTAIN patient, action *reassess* with fresh vitals, then *Re-run prediction* → real Level from ML; accept/override/escalate + notes recorded; audit history grows. |
| 7 | 5:00 | **Safety guard** | Try override of the SpO2-83 patient to Level 4 → HTTP 409: safety-forced emergencies cannot be lowered by the app. |
| 8 | 5:45 | **Queue + Recharts** | Queue tab: priority-sorted main lane, nurse lane, waiting-by-level bar chart, capacity banner when urgent waiting > available doctors; raise-priority buttons act only with nurse identity. |
| 9 | 6:45 | **Doctors & no-interrupt** | Doctor set busy → *Call next* refuses; set available → assigns the highest-priority waiter and recommends the next; *Complete consultation* frees the doctor. |
| 10 | 8:00 | **Emergency recall & evaluation** | Show `FULL_CODE/docs/MODEL_EVALUATION_REPORT.md`: validation emergency recall **98.78%** (2 misses vs baseline 77), primary score **0.4878 vs 0.4503**, abstain precision 82/82. |
| 11 | 9:00 | **FCFS vs priority** | `docs/QUEUE_SIMULATION_REPORT.md` + `simulation/comparison_chart.png`: simulated FCFS validated exactly against recorded waits; priority moves L1 mean wait 33.6 → 0.26 min, L2 38.65 → 0.50, alerts 4,782 → 1,403, overall mean unchanged. |
| 12 | 10:30 | **Limitations & responsible AI** | Synthetic data; no clinical validation; clinician-assisting only; residual two validation misses are exactly why the nurse lane and human-in-the-loop exist. |
