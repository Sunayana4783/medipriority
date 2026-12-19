"""
patient_routes.py — staff-based patient intake and patient information.

Exposes:
    POST /api/intake            — nurse/staff registers a patient, gets triage
                                 recommendation + queue position immediately
    GET  /api/visits            — list visits (recent first)
    GET  /api/visits/{visit_id} — full patient card: info, vitals history,
                                  latest prediction, queue position, reviews

Design notes:
  * Intake is staff-operated. Patients never fill forms themselves.
  * Missing values are ALLOWED (flagged, never silently defaulted) — the OPD
    desk routinely lacks vitals; the safety engine surfaces what is missing.
  * Implausible values are ALLOWED through intake (bounds only reject clearly
    impossible entries) and are flagged as data warnings by the safety engine,
    which distrusts rather than trusts recorded vitals.
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from database.database import (
    NurseReview, QueueRecord, TriagePrediction, Visit, Vitals,
)
from backend.dependencies import get_db
from backend.prediction_routes import predict_visit
from backend.queue_manager import enqueue_visit

router = APIRouter(prefix="/api", tags=["patients"])


# ── Schemas ───────────────────────────────────────────────────────────────────
class VitalsIn(BaseModel):
    # Bounds are intentionally loose: clearly mis-entered numeric values
    # (e.g. pulse 1544, temp 391, SpO2 999 — all present in the dataset) are
    # ACCEPTED here and flagged as implausible by the safety engine, which
    # distrusts recorded vitals per primer Section 8. Only non-numeric or
    # negative input is rejected.
    bp_systolic: Optional[float] = Field(None, ge=0, le=9999,
        description="mmHg; 0 means 'not measured' at this desk")
    bp_diastolic: Optional[float] = Field(None, ge=0, le=9999)
    pulse_bpm: Optional[float] = Field(None, ge=0, le=9999)
    temp_c: Optional[float] = Field(None, ge=0, le=9999,
        description="as entered; °F entries are converted by the safety engine")
    spo2_pct: Optional[float] = Field(None, ge=0, le=9999)


class IntakeRequest(BaseModel):
    visit_id: Optional[str] = Field(None,
        description="Leave blank to auto-generate (e.g. dataset IDs OPD-XXXX)")
    arrival_ts: Optional[datetime] = None          # defaults to now (UTC)
    age_years: Optional[int] = Field(None, ge=0, le=120)
    age_months: Optional[int] = Field(None, ge=0, le=23,
        description="populated only for children under 2; blank is EXPECTED for older patients")
    sex: Optional[str] = None                      # 'M' | 'F' | 'Other'
    pregnant: Optional[str] = None                 # 'Y' | 'N' | 'unknown' | ''
    arrival_mode: Optional[str] = None
    chief_complaint: Optional[str] = None
    known_conditions: Optional[str] = None
    current_medications: Optional[str] = None
    vitals: Optional[VitalsIn] = None

    @field_validator("sex")
    @classmethod
    def _sex_ok(cls, v):
        if v is None or v == "":
            return v
        if v not in ("M", "F", "Other"):
            raise ValueError("sex must be 'M', 'F' or 'Other'")
        return v

    @field_validator("pregnant")
    @classmethod
    def _preg_ok(cls, v):
        if v is None or v == "":
            return v
        if v not in ("Y", "N", "unknown"):
            raise ValueError("pregnant must be 'Y', 'N' or 'unknown'")
        return v


class IntakeResponse(BaseModel):
    visit_id: str
    missing_fields: List[str]
    recommendation: dict            # from prediction_routes.predict_visit
    queue: dict                    # lane, priority, position


class VisitSummary(BaseModel):
    visit_id: str
    arrival_ts: str
    status: str
    chief_complaint: Optional[str]
    age_years: Optional[int]
    sex: Optional[str]


class VisitDetail(VisitSummary):
    pregnant: Optional[str]
    arrival_mode: Optional[str]
    known_conditions: Optional[str]
    current_medications: Optional[str]
    vitals_history: List[dict]
    latest_prediction: Optional[dict]
    queue: Optional[dict]
    reviews: List[dict]


# ── Helpers ───────────────────────────────────────────────────────────────────
def _queue_payload(session: Session, visit_id: str) -> Optional[dict]:
    qr = session.query(QueueRecord).filter(QueueRecord.visit_id == visit_id).first()
    if qr is None:
        return None
    lane = (qr.sub_queue == "needs_nurse_assessment")
    ordering = (
        session.query(QueueRecord)
        .filter(QueueRecord.sub_queue == qr.sub_queue,
                QueueRecord.state.in_(("waiting", "assigned")),
                QueueRecord.priority_level <= qr.priority_level)
        .order_by(QueueRecord.priority_level.asc(),
                  QueueRecord.enqueued_at.asc())
        .all()
    )
    ahead = [r.visit_id for r in ordering if r.visit_id != visit_id]
    return {
        "priority_level": qr.priority_level,
        "sub_queue": qr.sub_queue,
        "state": qr.state,
        "position_in_lane": len(ahead) + 1,
        "patients_ahead": ahead,
        "enqueued_at": qr.enqueued_at.isoformat() if qr.enqueued_at else None,
        "reassessment_alert": bool(qr.reassessment_alert_at),
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────
@router.post("/intake", response_model=IntakeResponse)
def intake(req: IntakeRequest, session: Session = Depends(get_db)):
    """
    Staff-based intake: register visit + vitals, run safety+ML prediction,
    enqueue the patient, and return the recommendation with queue position.
    """
    visit_id = req.visit_id or f"OPD-U{uuid.uuid4().hex[:8].upper()}"
    if session.get(Visit, visit_id) is not None:
        raise HTTPException(status_code=409,
                            detail=f"visit_id {visit_id} already exists")

    visit = Visit(
        visit_id=visit_id,
        arrival_ts=req.arrival_ts or datetime.now(timezone.utc),
        age_years=req.age_years,
        age_months=req.age_months,
        sex=req.sex,
        pregnant=req.pregnant,
        arrival_mode=req.arrival_mode,
        chief_complaint=req.chief_complaint,
        known_conditions=req.known_conditions,
        current_medications=req.current_medications,
        source="manual",
        status="waiting",
    )
    session.add(visit)
    session.flush()

    if req.vitals is not None:
        v = req.vitals
        has_any = any(x is not None for x in (
            v.bp_systolic, v.bp_diastolic, v.pulse_bpm, v.temp_c, v.spo2_pct))
        if has_any:
            session.add(Vitals(
                visit_id=visit_id,
                bp_systolic=v.bp_systolic,
                bp_diastolic=v.bp_diastolic,
                pulse_bpm=v.pulse_bpm,
                temp_c=v.temp_c,
                spo2_pct=v.spo2_pct,
                entered_by="staff",
            ))
            session.flush()

    # Missing-field report (expected blanks are contextual, not errors)
    missing = [f for f in ("age_years", "sex", "chief_complaint")
               if getattr(visit, f) in (None, "")]
    if visit.age_years is None and visit.age_months is None:
        missing.append("age (neither years nor months)")
    if req.vitals is None or all(x is None for x in (
            req.vitals.bp_systolic, req.vitals.pulse_bpm,
            req.vitals.temp_c, req.vitals.spo2_pct)):
        missing.append("vitals (none recorded)")

    try:
        recommendation = predict_visit(session, visit_id)
    except Exception as exc:
        import traceback
        raise HTTPException(status_code=500, detail=f"Prediction error: {str(exc)}\n{traceback.format_exc()}")
    enqueue_visit(
        session,
        visit_id=visit_id,
        level=recommendation["triage_level"],
        abstain=recommendation["is_abstain"],
    )
    if recommendation["is_abstain"]:
        visit.status = "needs_nurse_assessment"

    queue = _queue_payload(session, visit_id) or {}
    return IntakeResponse(
        visit_id=visit_id,
        missing_fields=missing,
        recommendation=recommendation,
        queue=queue,
    )


@router.get("/visits", response_model=List[VisitSummary])
def list_visits(limit: int = 50, session: Session = Depends(get_db)):
    rows = (
        session.query(Visit)
        .order_by(Visit.arrival_ts.desc())
        .limit(max(1, min(limit, 500)))
        .all()
    )
    return [
        VisitSummary(
            visit_id=v.visit_id,
            arrival_ts=v.arrival_ts.isoformat() if v.arrival_ts else "",
            status=v.status,
            chief_complaint=v.chief_complaint,
            age_years=v.age_years,
            sex=v.sex,
        )
        for v in rows
    ]


@router.get("/visits/{visit_id}", response_model=VisitDetail)
def get_visit(visit_id: str, session: Session = Depends(get_db)):
    v = session.get(Visit, visit_id)
    if v is None:
        raise HTTPException(status_code=404, detail=f"Unknown visit {visit_id}")

    vitals_rows = (
        session.query(Vitals).filter(Vitals.visit_id == visit_id)
        .order_by(Vitals.measured_at.asc()).all()
    )
    pred = (
        session.query(TriagePrediction)
        .filter(TriagePrediction.visit_id == visit_id)
        .order_by(TriagePrediction.created_at.desc(),
                  TriagePrediction.prediction_id.desc())
        .first()
    )
    reviews = (
        session.query(NurseReview).filter(NurseReview.visit_id == visit_id)
        .order_by(NurseReview.reviewed_at.asc()).all()
    )

    latest_pred = None
    if pred is not None:
        latest_pred = {
            "prediction_id": pred.prediction_id,
            "triage_level": None if pred.is_abstain else pred.triage_level,
            "is_abstain": bool(pred.is_abstain),
            "department": pred.department,
            "red_flags": [f for f in (pred.red_flags or "").split(";") if f],
            "confidence": float(pred.confidence) if pred.confidence is not None else None,
            "decided_by": pred.decided_by,
            "safety_reason": pred.safety_reason or "",
            "amber_advisory": "",
            "data_warnings": [w for w in (pred.data_warnings or "").split(";") if w],
        }

    return VisitDetail(
        visit_id=v.visit_id,
        arrival_ts=v.arrival_ts.isoformat() if v.arrival_ts else "",
        status=v.status,
        chief_complaint=v.chief_complaint,
        age_years=v.age_years,
        sex=v.sex,
        pregnant=v.pregnant,
        arrival_mode=v.arrival_mode,
        known_conditions=v.known_conditions,
        current_medications=v.current_medications,
        vitals_history=[
            {
                "vitals_id": vit.vitals_id,
                "measured_at": vit.measured_at.isoformat() if vit.measured_at else "",
                "bp_systolic": float(vit.bp_systolic) if vit.bp_systolic is not None else None,
                "bp_diastolic": float(vit.bp_diastolic) if vit.bp_diastolic is not None else None,
                "pulse_bpm": float(vit.pulse_bpm) if vit.pulse_bpm is not None else None,
                "temp_c": float(vit.temp_c) if vit.temp_c is not None else None,
                "spo2_pct": float(vit.spo2_pct) if vit.spo2_pct is not None else None,
                "is_reassessment": bool(vit.is_reassessment),
            }
            for vit in vitals_rows
        ],
        latest_prediction=latest_pred,
        queue=_queue_payload(session, visit_id),
        reviews=[
            {
                "review_id": r.review_id,
                "action": r.action,
                "overridden_level": r.overridden_level,
                "overridden_department": r.overridden_department,
                "review_notes": r.review_notes or "",
                "reviewed_by": r.reviewed_by,
                "reviewed_at": r.reviewed_at.isoformat() if r.reviewed_at else "",
            }
            for r in reviews
        ],
    )
