"""
queue_manager.py — priority queue + doctor availability endpoints.

QUEUE RULES IMPLEMENTED (mapping the required rule list 1:1):
  1. Clinical urgency before arrival order:
     ordering key = (priority_level ASC, enqueued_at ASC, position_token ASC).
  2. FIFO within the same priority: enqueued_at breaks ties.
  3. ABSTAIN cases enter a separate `needs_nurse_assessment` lane
     (sub_queue column), never the main clinical queue.
  4. Waiting time is monitored: GET /api/queue returns per-patient waits
     and lane statistics; overdue waits raise reassessment alerts.
  5. Reassessment alerts: waiting beyond the primer's target
     time-to-doctor for the patient's level sets reassessment_alert_at.
  6. Waiting time ALONE never changes clinical priority. Only a nurse
     action (POST /api/queue/{visit_id}/priority) may change priority_level.
     Alerts flag; they never reorder.
  7. Nurse priority update: nurses reassess and update the priority
     (and may re-run prediction with fresh vitals via /api/predict).
  8. Doctor availability states: available | in_consultation |
     emergency_response | unavailable (DB CHECK constraint + endpoint).
  9. When a doctor becomes available, /api/queue/call-next recommends the
     highest-priority waiting patient from the main lane.
 10. Ongoing consultations are never interrupted: call-next refuses
     (HTTP 409) if the doctor is in_consultation or emergency_response.
 11. Capacity alert: when urgent (Level 1/2) waiting demand exceeds the
     number of available doctors, the API returns an explicit alert —
     patients are never silently downgraded to fit capacity.
"""
from __future__ import annotations

import sys
from pathlib import Path

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database.database import Doctor, NurseReview, QueueRecord, Visit
from backend.dependencies import get_db

router = APIRouter(prefix="/api", tags=["queue"])

# ── Wait-time targets (NOT clinical triage thresholds — they are the
#    primer's target time-to-doctor per level, used only for queue alerts) ─────
# Source: triage_primer.md Section 2 ("Target time to doctor").
WAIT_TARGET_MINUTES = {1: 0, 2: 15, 3: 60, 4: 120, 5: 240}

DOCTOR_STATES = ("available", "in_consultation", "emergency_response", "unavailable")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _wait_minutes(qr: QueueRecord) -> float:
    if qr.enqueued_at is None:
        return 0.0
    # enqueued_at may be naive under SQLite — normalise both sides to UTC-naive
    now = _now().replace(tzinfo=None)
    enq = qr.enqueued_at.replace(tzinfo=None) if qr.enqueued_at.tzinfo else qr.enqueued_at
    return max(0.0, (now - enq).total_seconds() / 60.0)


# ── Shared helpers (also used by patient_routes / nurse_review) ───────────────
def enqueue_visit(session: Session, visit_id: str,
                  level: Optional[int], abstain: bool) -> QueueRecord:
    """
    Insert the visit's single live queue record.
    ABSTAIN patients go to the nurse-assessment lane (priority_level uses a
    documented placeholder of 3 — lane ordering there is FIFO by time, so the
    placeholder never affects clinical priority).
    """
    existing = session.query(QueueRecord).filter(
        QueueRecord.visit_id == visit_id).first()
    if existing is not None:
        raise HTTPException(status_code=409,
                            detail=f"visit {visit_id} already has a queue record")
    priority = level if level is not None else 3
    token = (session.query(QueueRecord)
             .filter(QueueRecord.sub_queue ==
                     ("needs_nurse_assessment" if abstain else "main"))
             .count()) + 1
    qr = QueueRecord(
        visit_id=visit_id,
        priority_level=priority,
        sub_queue="needs_nurse_assessment" if abstain else "main",
        position_token=token,
        state="waiting",
    )
    session.add(qr)
    session.flush()
    return qr


def lane_records(session: Session, sub_queue: str,
                 states=("waiting",)) -> List[QueueRecord]:
    return (
        session.query(QueueRecord)
        .filter(QueueRecord.sub_queue == sub_queue,
                QueueRecord.state.in_(states))
        .order_by(QueueRecord.priority_level.asc(),
                  QueueRecord.enqueued_at.asc(),
                  QueueRecord.position_token.asc())
        .all()
    )


def update_alerts(session: Session) -> List[dict]:
    """Set reassessment_alert_at where the wait exceeded the level target."""
    alerts: List[dict] = []
    for qr in lane_records(session, "main") + lane_records(
            session, "needs_nurse_assessment"):
        target = WAIT_TARGET_MINUTES.get(qr.priority_level, 240)
        wait = _wait_minutes(qr)
        if wait > target and qr.reassessment_alert_at is None:
            qr.reassessment_alert_at = _now()
        if qr.reassessment_alert_at is not None and wait > target:
            alerts.append({
                "visit_id": qr.visit_id,
                "priority_level": qr.priority_level,
                "wait_minutes": round(wait, 1),
                "target_minutes": target,
                "sub_queue": qr.sub_queue,
                "message": (
                    "Waiting beyond target time-to-doctor for level "
                    f"{qr.priority_level}; nurse reassessment required. "
                    "Priority is NOT changed automatically."),
            })
    session.flush()
    return alerts


def _capacity(session: Session) -> dict:
    urgent_waiting = (
        session.query(QueueRecord)
        .filter(QueueRecord.sub_queue == "main",
                QueueRecord.state == "waiting",
                QueueRecord.priority_level <= 2)
        .count()
    )
    available_docs = (
        session.query(Doctor).filter(Doctor.status == "available").count()
    )
    busy_docs = (
        session.query(Doctor)
        .filter(Doctor.status.in_(("in_consultation", "emergency_response")))
        .count()
    )
    alert = urgent_waiting > available_docs
    return {
        "urgent_patients_waiting": urgent_waiting,
        "doctors_available": available_docs,
        "doctors_busy": busy_docs,
        "capacity_alert": alert,
        "capacity_message": (
            "URGENT DEMAND EXCEEDS AVAILABLE DOCTORS — escalate staffing; "
            "no patient priority will be downgraded to fit capacity."
            if alert else ""),
    }


# ── Schemas ───────────────────────────────────────────────────────────────────
class QueueEntry(BaseModel):
    visit_id: str
    priority_level: int
    sub_queue: str
    state: str
    wait_minutes: float
    reassessment_alert: bool
    chief_complaint: Optional[str] = None
    visit_status: Optional[str] = None


class QueueResponse(BaseModel):
    main_queue: List[QueueEntry]
    needs_nurse_assessment: List[QueueEntry]
    reassessment_alerts: List[dict]
    statistics: dict
    capacity: dict


class CallNextRequest(BaseModel):
    doctor_id: str


class CallNextResponse(BaseModel):
    assigned_visit_id: Optional[str] = None
    priority_level: Optional[int] = None
    doctor_id: str
    doctor_status: str
    message: str
    next_recommendation: Optional[dict] = None
    capacity: dict


class PriorityUpdateRequest(BaseModel):
    new_level: int = Field(..., ge=1, le=5)
    reviewed_by: str
    notes: Optional[str] = None
    move_to_main_queue: bool = False


class DoctorCreate(BaseModel):
    full_name: str
    specialty: Optional[str] = None


class DoctorStatusUpdate(BaseModel):
    status: str
    current_visit_id: Optional[str] = None


# ── Queue endpoints ───────────────────────────────────────────────────────────
@router.get("/queue", response_model=QueueResponse)
def get_queue(session: Session = Depends(get_db)):
    alerts = update_alerts(session)
    entries: dict[str, List[QueueEntry]] = {"main": [], "needs_nurse_assessment": []}
    for lane in ("main", "needs_nurse_assessment"):
        for qr in lane_records(session, lane):
            v = session.get(Visit, qr.visit_id)
            entries[lane].append(QueueEntry(
                visit_id=qr.visit_id,
                priority_level=qr.priority_level,
                sub_queue=qr.sub_queue,
                state=qr.state,
                wait_minutes=round(_wait_minutes(qr), 1),
                reassessment_alert=bool(qr.reassessment_alert_at),
                chief_complaint=(v.chief_complaint if v else None),
                visit_status=(v.status if v else None),
            ))
    all_main = entries["main"]
    stats = {
        "main_queue_length": len(all_main),
        "nurse_assessment_queue_length": len(entries["needs_nurse_assessment"]),
        "waiting_by_level": {str(l): sum(1 for e in all_main
                                         if e.priority_level == l)
                             for l in range(1, 6)},
        "max_wait_minutes": max((e.wait_minutes for e in all_main), default=0.0),
        "mean_wait_minutes": (
            round(sum(e.wait_minutes for e in all_main) / len(all_main), 1)
            if all_main else 0.0),
    }
    return QueueResponse(
        main_queue=all_main,
        needs_nurse_assessment=entries["needs_nurse_assessment"],
        reassessment_alerts=alerts,
        statistics=stats,
        capacity=_capacity(session),
    )


@router.post("/queue/call-next", response_model=CallNextResponse)
def call_next(req: CallNextRequest, session: Session = Depends(get_db)):
    """
    A doctor became available: assign the highest-priority waiting patient.
    Never interrupts an ongoing consultation (rule 10).
    """
    doctor = session.get(Doctor, req.doctor_id)
    if doctor is None:
        raise HTTPException(status_code=404, detail="Unknown doctor")
    if doctor.status == "in_consultation":
        raise HTTPException(status_code=409, detail=(
            f"Doctor is in an ongoing consultation (visit "
            f"{doctor.current_visit_id}); the consultation is not interrupted."))
    if doctor.status == "emergency_response":
        raise HTTPException(status_code=409, detail=(
            "Doctor is responding to an emergency; call-next is refused."))

    doctor.status = "available"          # normalise unavailable -> available
    doctor.status_updated_at = _now()

    waiting = lane_records(session, "main", states=("waiting",))
    capacity = _capacity(session)
    if not waiting:
        return CallNextResponse(
            assigned_visit_id=None, doctor_id=doctor.doctor_id,
            doctor_status="available",
            message="No patients waiting in the main queue.",
            next_recommendation=None, capacity=capacity)

    top = waiting[0]                     # rule 1 + 2 ordering
    top.state = "in_consultation"
    top.assigned_doctor_id = doctor.doctor_id
    top.dequeued_at = _now()
    visit = session.get(Visit, top.visit_id)
    if visit is not None:
        visit.status = "in_consultation"
    doctor.status = "in_consultation"
    doctor.current_visit_id = top.visit_id
    doctor.status_updated_at = _now()
    session.flush()

    # Rule 9: after assigning, recommend the NEXT highest-priority patient
    remaining = lane_records(session, "main", states=("waiting",))
    next_rec = None
    if remaining:
        nxt = remaining[0]
        next_rec = {
            "visit_id": nxt.visit_id,
            "priority_level": nxt.priority_level,
            "wait_minutes": round(_wait_minutes(nxt), 1),
        }

    return CallNextResponse(
        assigned_visit_id=top.visit_id,
        priority_level=top.priority_level,
        doctor_id=doctor.doctor_id,
        doctor_status="in_consultation",
        message=(f"Assigned highest-priority waiting patient "
                 f"(Level {top.priority_level})."),
        next_recommendation=next_rec,
        capacity=_capacity(session),
    )


@router.post("/queue/{visit_id}/complete")
def complete_consultation(visit_id: str, session: Session = Depends(get_db)):
    """Mark a consultation complete; the doctor becomes available again."""
    qr = session.query(QueueRecord).filter(QueueRecord.visit_id == visit_id).first()
    if qr is None:
        raise HTTPException(status_code=404, detail="Unknown queue record")
    doctor_id = qr.assigned_doctor_id
    qr.state = "completed"
    qr.dequeued_at = _now()
    visit = session.get(Visit, visit_id)
    if visit is not None:
        visit.status = "completed"
    if doctor_id:
        doc = session.get(Doctor, doctor_id)
        if doc is not None:
            doc.status = "available"
            doc.current_visit_id = None
            doc.status_updated_at = _now()
    session.flush()
    remaining = lane_records(session, "main", states=("waiting",))
    nxt = remaining[0].visit_id if remaining else None
    return {
        "visit_id": visit_id,
        "state": "completed",
        "doctor_now": "available",
        "recommended_next_visit_id": nxt,
    }


@router.post("/queue/{visit_id}/priority")
def update_priority(visit_id: str, req: PriorityUpdateRequest,
                    session: Session = Depends(get_db)):
    """
    Nurse-driven priority update (rule 7). Waiting time alone never does this
    (rule 6) — the request must come from a named reviewer.
    """
    qr = session.query(QueueRecord).filter(QueueRecord.visit_id == visit_id).first()
    if qr is None:
        raise HTTPException(status_code=404, detail="Unknown queue record")
    old = qr.priority_level
    qr.priority_level = req.new_level
    if req.move_to_main_queue and qr.sub_queue == "needs_nurse_assessment":
        qr.sub_queue = "main"
        qr.reassessment_alert_at = None
    visit = session.get(Visit, visit_id)
    if visit is not None and visit.status == "needs_nurse_assessment":
        visit.status = "waiting"
    session.add(NurseReview(
        visit_id=visit_id,
        action="reassess",
        overridden_level=req.new_level,
        review_notes=req.notes or "",
        reviewed_by=req.reviewed_by,
    ))
    session.flush()
    return {
        "visit_id": visit_id,
        "previous_priority": old,
        "new_priority": req.new_level,
        "sub_queue": qr.sub_queue,
        "updated_by": req.reviewed_by,
        "note": "Priority changes are recorded with the reviewer's identity.",
    }


# ── Doctor endpoints ──────────────────────────────────────────────────────────
@router.get("/doctors")
def list_doctors(session: Session = Depends(get_db)):
    docs = session.query(Doctor).order_by(Doctor.full_name.asc()).all()
    return [
        {
            "doctor_id": d.doctor_id,
            "full_name": d.full_name,
            "specialty": d.specialty,
            "status": d.status,
            "current_visit_id": d.current_visit_id,
        }
        for d in docs
    ]


@router.post("/doctors")
def create_doctor(req: DoctorCreate, session: Session = Depends(get_db)):
    doc = Doctor(full_name=req.full_name, specialty=req.specialty,
                 status="unavailable")
    session.add(doc)
    session.flush()
    return {"doctor_id": doc.doctor_id, "status": doc.status}


@router.patch("/doctors/{doctor_id}/status")
def set_doctor_status(doctor_id: str, req: DoctorStatusUpdate,
                      session: Session = Depends(get_db)):
    if req.status not in DOCTOR_STATES:
        raise HTTPException(status_code=422, detail=(
            f"status must be one of {DOCTOR_STATES}"))
    doc = session.get(Doctor, doctor_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Unknown doctor")
    doc.status = req.status
    doc.current_visit_id = req.current_visit_id
    doc.status_updated_at = _now()
    session.flush()

    # When a doctor becomes available, surface the recommendation immediately
    recommendation = None
    if req.status == "available":
        waiting = lane_records(session, "main", states=("waiting",))
        if waiting:
            nxt = waiting[0]
            recommendation = {
                "visit_id": nxt.visit_id,
                "priority_level": nxt.priority_level,
                "wait_minutes": round(_wait_minutes(nxt), 1),
            }
    return {
        "doctor_id": doctor_id,
        "status": doc.status,
        "current_visit_id": doc.current_visit_id,
        "recommended_next_patient": recommendation,
    }
