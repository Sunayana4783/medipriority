# HC-01 Queue Simulation Report — FCFS vs Priority

Sources: executed runs of `simulation/queue_simulation.py` and
`simulation/compare_fcfs.py`; machine-written artefacts
`simulation_results.json`, `comparison_report.json`, `comparison_chart.png`.

## 1. Design and validation

- Population: all 30,327 logged visits (21,455 train days with ground-truth
  levels; 8,692 test days with our predicted levels; 180 predicted-ABSTAIN).
  Two doctors (problem statement); consultation duration = recorded
  `consult_minutes`; consultations never interrupted.
- ABSTAIN lane: single nurse station, 0.5 min assessment (~30 s nurse triage),
  then re-entry to the main queue at an assessed Level 4.
- Wait targets per level = the primer's target time-to-doctor (0/15/60/120/240
  min); overdue waits raise reassessment alerts — they never change priority.
- **Validation**: the simulated FCFS policy reproduces the log's recorded FCFS
  waits (`fcfs_consult_start_ts − arrival_ts`) exactly on every statistic and
  every level (overall mean 36.14 min, max 151.73; per-level means identical
  to 0.01 min). The simulator's mechanics therefore match the recorded
  two-server FCFS process, not merely an approximation of it.

## 2. Results (38 OPD days, all patients served under both policies)

| Level | n | Recorded FCFS mean (max) | Simulated priority mean (max) | Δ mean |
|---|---|---|---|---|
| 1 | 137 | 33.60 (147.97) | **0.26 (1.27)** | −33.34 |
| 2 | 4,616 | 38.65 (149.63) | **0.50 (3.63)** | −38.15 |
| 3 | 4,561 | 34.60 (151.57) | 0.53 (24.52) | −34.07 |
| 4 | 12,487 | 36.02 (151.65) | 13.42 (155.92) | −22.60 |
| 5 | 8,526 | 35.82 (151.73) | 108.20 (367.33) | +72.38 |

- Urgency-target compliance: L2 within its 15-min target rises **33.0% →
  100%**; L3 82.2% → 100%; L4 94.0% → 98.6%. L1's 0-minute target is met only
  8.8% of the time purely because any nonzero wait fails a zero target; its
  meaningful figures are mean 0.26 min and max 1.27 min.
- Overall mean wait is conserved (36.14 → 36.10 min) with the identical number
  of consultations: urgency-first re-orders waiting time, it does not create
  capacity. The freed urgent minutes are paid for by Level-5 waits
  (+72 min mean; 87.1% still within the 240-min routine target).
- Reassessment alerts fall 4,782 → 1,403; urgent arrivals finding both
  doctors already occupied: 4,282 vs 4,295 — i.e. urgent demand still exceeds
  the two-doctor capacity, which is why the live system raises capacity alerts
  instead of silently downgrading priority.

## 3. Assumptions and honest scope

A1 two parallel doctors; A2 durations = recorded `consult_minutes`;
A3 no interruption of ongoing consultations; A4 ABSTAIN handling as above;
A5 waits measured start-minus-arrival with primer targets; A6 no-shows,
referrals, breaks and shift changes unmodelled; levels for test days are our
predictions, not hidden truth.

This is a queueing model on synthetic data under stated assumptions. It
demonstrates the *ordering* consequence of the proposed queue rules under
identical recorded arrivals and durations. It does **not** prove real-world
clinical benefit.
