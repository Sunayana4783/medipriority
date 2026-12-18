"""
nurse_review.py — human-in-the-loop review endpoints.

Exposes:
    POST /api/reviews  — record a nurse decision on a prediction
    GET  /api/reviews  — review history (optionally filtered by visit)

Supported actions:
    accept    — nurse confirms the recommendation (final decision recorded)
    override  — nurse replaces level/department/red-flags; queue priority is
                updated accordingly (the nurse stays the final authority)
    escalate  — nurse raises urgency (level lowered); queue priority updated
    reassess  — nurse requests a fresh assessment (optionally after new
                vitals); a new vitals row can be attached, then /api/predict
                can be re-run
    note      — free-text annotation only

Safety contract: overrides may RAISE urgency freely. Lowering urgency below a
safety-engine forced Level 1/2 is refused — the hard rule layer cannot be
talked down by the application.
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

from database.database import (
    NurseReview, QueueRecord, TriagePrediction, Visit, Vitals,
)
from backend.dependencies import get_db

router = APIRouter(prefix="/api", tags=["nurse-review"])

ACTIONS = ("accept", "override", "reassess", "escalate", "note")


# ── Schemas ───────────────────────────────────────────────────────────────────
class VitalsUpdate(BaseModel):
    # Loose bounds for the same reason as IntakeRequest.vitals (see above).
    bp_systolic: Optional[float] = Field(None, ge=0, le=9999)
    bp_diastolic: Optional[float] = Field(None, ge=0, le=9999)
    pulse_bpm: Optional[float] = Field(None, ge=0, le=9999)
    temp_c: Optional[float] = Field(None, ge=0, le=9999)
    spo2_pct: Optional[float] = Field(None, ge=0, le=9999)


class ReviewRequest(BaseModel):
    visit_id: str
    action: str
    reviewed_by: str
    review_notes: Optional[str] = None
    # override/escalate fields:
    overridden_level: Optional[int] = Field(None, ge=1, le=5)
    overridden_department: Optional[str] = None
    overridden_red_flags: Optional[str] = None
    # reassess may attach fresh vitals:
    new_vitals: Optional[VitalsUpdate] = None


class ReviewRecord(BaseModel):
    review_id: str
    visit_id: str
    action: str
    overridden_level: Optional[int]
    overridden_department: Optional[str]
    overridden_red_flags: Optional[str]
    review_notes: Optional[str]
    reviewed_by: str
    reviewed_at: str


# ── Helpers ───────────────────────────────────────────────────────────────────
def _latest_prediction(session: Session, visit_id: str) -> Optional[TriagePrediction]:
    return (
        session.query(TriagePrediction)
        .filter(TriagePrediction.visit_id == visit_id)
        .order_by(TriagePrediction.created_at.desc(),
                  TriagePrediction.prediction_id.desc())
        .first()
    )


def _apply_priority(session: Session, visit_id: str, new_level: int,
                    to_main: bool) -> None:
    """Reflect a nurse override/escalation on the live queue record."""
    qr = session.query(QueueRecord).filter(QueueRecord.visit_id == visit_id).first()
    if qr is None:
        return
    qr.priority_level = new_level
    if to_main and qr.sub_queue == "needs_nurse_assessment":
        qr.sub_queue = "main"
    qr.reassessment_alert_at = None
    visit = session.get(Visit, visit_id)
    if visit is not None and visit.status == "needs_nurse_assessment":
        visit.status = "waiting"


# ── Endpoints ─────────────────────────────────────────────────────────────────
@router.post("/reviews", response_model=ReviewRecord)
def submit_review(req: ReviewRequest, session: Session = Depends(get_db)):
    visit = session.get(Visit, req.visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail=f"Unknown visit {req.visit_id}")
    if req.action not in ACTIONS:
        raise HTTPException(status_code=422,
                            detail=f"action must be one of {ACTIONS}")

    pred = _latest_prediction(session, req.visit_id)

    # Safety guard: cannot lower a safety-engine forced emergency
    if req.action in ("override", "escalate"):
        if req.overridden_level is None:
            raise HTTPException(status_code=422,
                                detail="override/escalate requires overridden_level")
        if (pred is not None and pred.decided_by == "safety_engine"
                and pred.is_emergency and req.overridden_level > 2):
            raise HTTPException(status_code=409, detail=(
                "Refused: this prediction was forced by the hard-coded safety "
                "engine (Level 1/2). Clinical urgency cannot be lowered below "
                "Level 2 through the application; escalate to a physician instead."))
        _apply_priority(session, req.visit_id, req.overridden_level,
                        to_main=True)

    # Attach fresh vitals on reassessment (appended, never overwriting history)
    if req.action == "reassess" and req.new_vitals is not None:
        nv = req.new_vitals
        has_any = any(x is not None for x in (
            nv.bp_systolic, nv.bp_diastolic, nv.pulse_bpm, nv.temp_c, nv.spo2_pct))
        if has_any:
            session.add(Vitals(
                visit_id=req.visit_id,
                bp_systolic=nv.bp_systolic,
                bp_diastolic=nv.bp_diastolic,
                pulse_bpm=nv.pulse_bpm,
                temp_c=nv.temp_c,
                spo2_pct=nv.spo2_pct,
                entered_by="nurse",
                is_reassessment=True,
                measured_at=datetime.now(timezone.utc),
            ))

    review = NurseReview(
        visit_id=req.visit_id,
        prediction_id=pred.prediction_id if pred is not None else None,
        action=req.action,
        overridden_level=req.overridden_level,
        overridden_department=req.overridden_department,
        overridden_red_flags=req.overridden_red_flags,
        review_notes=req.review_notes,
        reviewed_by=req.reviewed_by,
    )
    session.add(review)
    session.flush()

    return ReviewRecord(
        review_id=review.review_id,
        visit_id=review.visit_id,
        action=review.action,
        overridden_level=review.overridden_level,
        overridden_department=review.overridden_department,
        overridden_red_flags=review.overridden_red_flags,
        review_notes=review.review_notes,
        reviewed_by=review.reviewed_by,
        reviewed_at=review.reviewed_at.isoformat() if review.reviewed_at else "",
    )


@router.get("/reviews", response_model=List[ReviewRecord])
def list_reviews(visit_id: Optional[str] = None,
                 limit: int = 100,
                 session: Session = Depends(get_db)):
    q = session.query(NurseReview)
    if visit_id:
        q = q.filter(NurseReview.visit_id == visit_id)
    rows = (q.order_by(NurseReview.reviewed_at.desc())
             .limit(max(1, min(limit, 500))).all())
    return [
        ReviewRecord(
            review_id=r.review_id,
            visit_id=r.visit_id,
            action=r.action,
            overridden_level=r.overridden_level,
            overridden_department=r.overridden_department,
            overridden_red_flags=r.overridden_red_flags,
            review_notes=r.review_notes,
            reviewed_by=r.reviewed_by,
            reviewed_at=r.reviewed_at.isoformat() if r.reviewed_at else "",
        )
        for r in rows
    ]
