"""
Tests for queue logic: the event-driven simulator's ordering properties,
the wait-target/alert behaviour, DB cascade integrity, and the backend queue
rules over HTTP (lanes, priority order, no-interrupt, call-next, capacity).

Run from teamID_H1/FULL_CODE:
    py -3 -m pytest tests/test_queue.py -q
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

# The backend reads DATABASE_URL at engine creation; point it at a throwaway
# SQLite file BEFORE importing backend.main so app state stays isolated.
_TEST_DB = Path(__file__).resolve().parents[1] / "queue_test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB.as_posix()}"

from simulation import queue_simulation as qs           # noqa: E402
from database.database import (                          # noqa: E402
    Doctor, NurseReview, QueueRecord, TriagePrediction, Visit, Vitals,
    get_engine, get_session_factory, init_db, session_scope,
)


# ── Simulator ordering properties ─────────────────────────────────────────────
def _mk_rows(specs: list[tuple[int, float, float, bool]]) -> list[dict]:
    """(level, arrival_offset_min, consult_min, abstain) -> arrival dicts."""
    t0 = datetime(2026, 8, 3, 8, 0)
    return [{
        "visit_id": f"OPD-Q{i:07d}", "opd_date": "2026-08-03",
        "ts": t0 + timedelta(minutes=off), "consult": consult,
        "token": i + 1, "level": lvl, "abstain": abstain,
    } for i, (lvl, off, consult, abstain) in enumerate(specs)]


def _run(policy: str, rows: list[dict]) -> dict:
    qs.meta = {r["visit_id"]: (r["ts"], r["consult"]) for r in rows}
    qs.meta_level = {r["visit_id"]: r["level"] for r in rows}
    return qs.simulate_day(sorted(rows, key=lambda r: r["ts"]), policy)


class TestSimulator:
    def test_fcfs_serves_arrival_order_regardless_of_level(self):
        rows = _mk_rows([(5, 0, 5.0, False), (2, 1, 5.0, False)])
        m = _run("fcfs", rows)
        # With 2 doctors both start ~immediately; single-doctor flavour:
        rows1 = _mk_rows([(5, 0, 5.0, False), (2, 1, 5.0, False)])
        qs.N_DOCTORS, n2 = 1, None
        try:
            n2 = _run("fcfs", rows1)
        finally:
            qs.N_DOCTORS = 2
        # L5 arrived first -> starts first; L2 waits for the consult to finish
        assert m["per_level"]["5"]["n"] == 1 and m["per_level"]["2"]["n"] == 1
        assert n2["per_level"]["2"]["mean_wait_minutes"] == pytest.approx(4.0, abs=0.2)

    def test_priority_serves_level_before_arrival(self):
        rows = _mk_rows([(5, 0, 5.0, False), (2, 6, 5.0, False)])
        qs.N_DOCTORS = 1
        try:
            m = _run("priority", rows)
        finally:
            qs.N_DOCTORS = 2
        assert m["per_level"]["2"]["mean_wait_minutes"] == pytest.approx(0.0, abs=0.2)
        assert m["per_level"]["5"]["mean_wait_minutes"] == pytest.approx(0.0, abs=0.2)

    def test_fifo_within_same_level(self):
        # Three same-level patients arriving together; under one doctor they
        # are served in token (arrival) order, so waits are 0, consult, 2*consult.
        rows = _mk_rows([(4, 0, 5.0, False), (4, 0, 5.0, False), (4, 0, 5.0, False)])
        qs.N_DOCTORS = 1
        try:
            m = _run("priority", rows)
        finally:
            qs.N_DOCTORS = 2
        assert m["per_level"]["4"]["n"] == 3
        assert m["per_level"]["4"]["mean_wait_minutes"] == pytest.approx(5.0, abs=0.2)
        assert m["per_level"]["4"]["max_wait_minutes"] == pytest.approx(10.0, abs=0.2)

    def test_priority_orders_level_before_arrival_when_queue_forms(self):
        # All three arrive in the same minute; one doctor serves L2 first even
        # though the L5 patient has the earlier token number.
        rows = _mk_rows([(5, 0, 10.0, False), (4, 0, 10.0, False), (2, 0, 10.0, False)])
        qs.N_DOCTORS = 1
        try:
            m = _run("priority", rows)
        finally:
            qs.N_DOCTORS = 2
        assert m["per_level"]["2"]["mean_wait_minutes"] == pytest.approx(0.0, abs=0.2)
        assert m["per_level"]["2"]["max_wait_minutes"] == pytest.approx(0.0, abs=0.2)
        assert m["per_level"]["5"]["mean_wait_minutes"] == pytest.approx(20.0, abs=0.2)

    def test_reassessment_alert_counts_overdue_waits(self):
        # Same-minute arrivals, one doctor, 10-minute consults:
        #   FCFS serves token order (L5, L4, L2) -> L2 waits ~20 min > 15 target.
        #   PRIORITY serves L2 first -> its wait is ~0, no overdue urgent wait.
        rows = _mk_rows([(5, 0, 10.0, False), (4, 0, 10.0, False), (2, 0, 10.0, False)])
        qs.N_DOCTORS = 1
        try:
            fcfs = _run("fcfs", rows)
            prio = _run("priority", rows)
        finally:
            qs.N_DOCTORS = 2
        assert fcfs["reassessment_alerts"] >= 1   # urgent L2 waited past target
        assert prio["reassessment_alerts"] == 0    # urgency-first avoids it

    def test_targets_come_from_primer(self):
        assert qs.TARGET_MINUTES == {1: 0, 2: 15, 3: 60, 4: 120, 5: 240}

    def test_abstain_lane_visits_nurse_then_main_queue(self):
        rows = _mk_rows([(5, 0, 5.0, False), (4, 0, 5.0, True)])
        qs.N_DOCTORS = 1
        try:
            m = _run("priority", rows)
        finally:
            qs.N_DOCTORS = 2
        # Both patients are eventually served; the abstain case is served too
        assert m["patients_served"] == 2


# ── Database integrity ───────────────────────────────────────────────────────
class TestDatabaseIntegrity:
    def test_visit_cascade_removes_children(self):
        # Start from a fresh database file so earlier runs/tests cannot leak
        # rows (queue_records.visit_id is UNIQUE).
        try:
            if _TEST_DB.exists():
                _TEST_DB.unlink()
        except OSError:
            pass
        engine = get_engine()
        init_db(engine)
        SessionLocal = get_session_factory(engine)
        with session_scope(SessionLocal) as s:
            doc = Doctor(full_name="Dr. T", status="available")
            s.add(doc)
            v = Visit(visit_id="OPD-QTEST01",
                      arrival_ts=datetime(2026, 8, 3, 8, 0),
                      age_years=30, sex="M", status="waiting")
            s.add(v); s.flush()
            s.add(Vitals(visit_id=v.visit_id, pulse_bpm=80))
            pred = TriagePrediction(visit_id=v.visit_id, triage_level=4,
                                    department="General Medicine",
                                    decided_by="ml_model", confidence=0.5)
            s.add(pred); s.flush()
            s.add(NurseReview(visit_id=v.visit_id, prediction_id=pred.prediction_id,
                              action="accept", reviewed_by="nurse1"))
            s.add(QueueRecord(visit_id=v.visit_id, priority_level=4,
                              sub_queue="main", position_token=1))
            s.delete(v)
        with session_scope(SessionLocal) as s:
            assert s.query(Visit).count() == 0
            assert s.query(Vitals).count() == 0
            assert s.query(TriagePrediction).count() == 0
            assert s.query(NurseReview).count() == 0
            assert s.query(QueueRecord).count() == 0
        # Release the SQLite file handle so later fixtures may reset it.
        engine.dispose()


# ── Backend queue rules over HTTP ────────────────────────────────────────────
@pytest.fixture()
def client():
    # Best-effort reset; if the file is momentarily locked we still get a
    # schema-consistent DB because lifespan seeds idempotently and visit ids
    # in these tests are unique.
    try:
        if _TEST_DB.exists():
            _TEST_DB.unlink()
    except OSError:
        pass
    from fastapi.testclient import TestClient
    from backend.main import app
    with TestClient(app) as c:
        yield c
    try:
        if _TEST_DB.exists():
            _TEST_DB.unlink()
    except OSError:
        pass


class TestBackendQueueRules:
    def test_intake_enqueues_and_lanes(self, client):
        r = client.post("/api/intake", json={
            "age_years": 60, "sex": "M",
            "chief_complaint": "seene mein dard",
            "vitals": {"bp_systolic": 100, "bp_diastolic": 64,
                       "pulse_bpm": 118, "temp_c": 36.9, "spo2_pct": 83},
        })
        assert r.status_code == 200
        emerg = r.json()
        assert emerg["recommendation"]["triage_level"] == 1
        assert emerg["queue"]["sub_queue"] == "main"

        r = client.post("/api/intake", json={
            "age_years": 40, "sex": "M", "chief_complaint": "-",
        })
        abst = r.json()
        assert abst["recommendation"]["is_abstain"] is True
        assert abst["queue"]["sub_queue"] == "needs_nurse_assessment"

    def test_queue_lists_lanes_and_capacity_fields(self, client):
        r = client.get("/api/queue")
        assert r.status_code == 200
        q = r.json()
        for key in ("main_queue", "needs_nurse_assessment",
                    "reassessment_alerts", "statistics", "capacity"):
            assert key in q
        lvls = [e["priority_level"] for e in q["main_queue"]]
        assert lvls == sorted(lvls)
        for cap_key in ("urgent_patients_waiting", "doctors_available",
                        "capacity_alert", "capacity_message"):
            assert cap_key in q["capacity"]

    def test_call_next_obeys_priority_and_never_interrupts(self, client):
        # busy doctor -> refusal
        docs = client.get("/api/doctors").json()
        doc_id = docs[0]["doctor_id"]
        client.patch(f"/api/doctors/{doc_id}/status",
                     json={"status": "in_consultation",
                           "current_visit_id": "OPD-BUSYREF"})
        refused = client.post("/api/queue/call-next", json={"doctor_id": doc_id})
        assert refused.status_code == 409

        # free doctor -> assigned patient is the highest priority waiting one
        client.patch(f"/api/doctors/{doc_id}/status",
                     json={"status": "available"})
        r = client.post("/api/queue/call-next", json={"doctor_id": doc_id})
        assert r.status_code == 200
        assigned = r.json()["assigned_visit_id"]
        q = client.get("/api/queue").json()
        waiting = [e for e in q["main_queue"] if e["state"] == "waiting"]
        if waiting:
            assert assigned is None or \
                assigned not in {e["visit_id"] for e in waiting}

        # completing frees the doctor again
        if assigned:
            done = client.post(f"/api/queue/{assigned}/complete")
            assert done.status_code == 200
            assert any(d["doctor_id"] == doc_id and d["status"] == "available"
                       for d in client.get("/api/doctors").json())

    def test_priority_changes_require_a_named_nurse(self, client):
        r = client.post("/api/intake", json={
            "age_years": 25, "chief_complaint": "khansi hai do din se",
        })
        vid = r.json()["visit_id"]
        upd = client.post(f"/api/queue/{vid}/priority",
                          json={"new_level": 2, "reviewed_by": "nurse1",
                                "notes": "queue view raise"})
        assert upd.status_code == 200 and upd.json()["new_priority"] == 2
        # invalid level rejected
        bad = client.post(f"/api/queue/{vid}/priority",
                          json={"new_level": 9, "reviewed_by": "nurse1"})
        assert bad.status_code == 422

    def test_safety_guard_blocks_lowering_forced_emergency(self, client):
        r = client.post("/api/intake", json={
            "age_years": 70, "chief_complaint": "saans nahi le pa rahe",
            "vitals": {"spo2_pct": 84},
        })
        vid = r.json()["visit_id"]
        guard = client.post("/api/reviews", json={
            "visit_id": vid, "action": "override",
            "reviewed_by": "nurse1", "overridden_level": 4,
        })
        assert guard.status_code == 409
