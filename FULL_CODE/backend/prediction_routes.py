"""
prediction_routes.py — triage prediction endpoints.

Exposes:
    POST /api/predict/{visit_id}      — run (or re-run) prediction for a visit
    GET  /api/predictions/{visit_id}  — prediction history (audit trail)

Also exposes helpers used by other backend modules:
    get_models()                      — lazy, cached model artefact loader
    predict_visit(session, visit_id)  — full recommendation for one visit
"""
from __future__ import annotations

import sys
from pathlib import Path

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

from typing import Optional

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from database.database import TriagePrediction, Visit, Vitals
from backend.dependencies import get_db
from ml import predict as predict_mod
from safety_engine.safety_checks import run_safety_checks

router = APIRouter(prefix="/api", tags=["predictions"])

# ── Lazy model cache ──────────────────────────────────────────────────────────
_MODELS_CACHE: Optional[dict] = None


def get_models() -> dict:
    """Load model artefacts once per process (they are ~60 MB on disk)."""
    global _MODELS_CACHE
    if _MODELS_CACHE is None:
        _MODELS_CACHE = predict_mod._load_models()
    return _MODELS_CACHE


# ── Schemas ───────────────────────────────────────────────────────────────────
class Recommendation(BaseModel):
    visit_id: str
    prediction_id: str
    triage_level: Optional[int] = None      # None when ABSTAIN
    is_abstain: bool
    department: str
    red_flags: list[str]
    confidence: float
    decided_by: str                          # safety_engine | ml_model | abstain_rule
    safety_reason: str
    amber_advisory: str
    data_warnings: list[str]


class PredictionRecord(BaseModel):
    prediction_id: str
    triage_level: int
    department: str
    red_flags: list[str]
    confidence: Optional[float]
    decided_by: str
    safety_reason: Optional[str]
    data_warnings: list[str]
    is_abstain: bool
    is_emergency: bool
    created_at: str


# ── Core helper ───────────────────────────────────────────────────────────────
def predict_visit(session: Session, visit_id: str) -> dict:
    """
    Produce one full recommendation for a visit (uses the LATEST vitals row),
    persist it as a triage_predictions row, and return a plain dict.
    """
    visit = session.get(Visit, visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail=f"Unknown visit {visit_id}")

    latest_vitals = (
        session.query(Vitals)
        .filter(Vitals.visit_id == visit_id)
        .order_by(Vitals.measured_at.desc(), Vitals.vitals_id.desc())
        .first()
    )

    def _num(val):
        return "" if val is None else str(val)

    row = {
        "visit_id": visit.visit_id,
        "arrival_ts": visit.arrival_ts.isoformat() if visit.arrival_ts else "",
        "age_years": str(visit.age_years) if visit.age_years is not None else "",
        "age_months": str(visit.age_months) if visit.age_months is not None else "",
        "sex": visit.sex or "",
        "pregnant": visit.pregnant or "",
        "arrival_mode": visit.arrival_mode or "",
        "bp_systolic": _num(latest_vitals.bp_systolic) if latest_vitals else "",
        "bp_diastolic": _num(latest_vitals.bp_diastolic) if latest_vitals else "",
        "pulse_bpm": _num(latest_vitals.pulse_bpm) if latest_vitals else "",
        "temp_c": _num(latest_vitals.temp_c) if latest_vitals else "",
        "spo2_pct": _num(latest_vitals.spo2_pct) if latest_vitals else "",
        "chief_complaint": visit.chief_complaint or "",
        "known_conditions": visit.known_conditions or "",
        "current_medications": visit.current_medications or "",
    }
    df = pd.DataFrame([row])

    # ML + keyword pipeline output (submission-format row)
    sub_row = predict_mod.predict_batch(df, get_models()).iloc[0]

    # Safety engine decision for provenance + human-readable reasons
    decision = run_safety_checks(df.iloc[0])

    level_raw = str(sub_row["triage_level"])
    is_abstain = level_raw == "ABSTAIN"
    level = None if is_abstain else int(level_raw)

    if decision.forced_level in (1, 2):
        decided_by = "safety_engine"
    elif is_abstain:
        decided_by = "abstain_rule"
    else:
        decided_by = "ml_model"

    flags = [f for f in str(sub_row["red_flags"]).split(";") if f]

    pred = TriagePrediction(
        visit_id=visit_id,
        # NOT NULL column: 4 is a documented placeholder value for ABSTAIN rows;
        # is_abstain=False/True disambiguates.
        triage_level=level if level is not None else 4,
        department=sub_row["department"] or "",
        red_flags=";".join(flags),
        confidence=float(sub_row["confidence"]),
        decided_by=decided_by,
        safety_reason=decision.reason or "",
        data_warnings=";".join(decision.warnings),
        is_abstain=is_abstain,
        is_emergency=level is not None and level <= 2,
        model_version="rf-2026-12",
    )
    session.add(pred)
    session.flush()

    return {
        "prediction_id": pred.prediction_id,
        "visit_id": visit_id,
        "triage_level": level,
        "is_abstain": is_abstain,
        "department": sub_row["department"] or "",
        "red_flags": flags,
        "confidence": float(sub_row["confidence"]),
        "decided_by": decided_by,
        "safety_reason": decision.reason or "",
        "amber_advisory": decision.amber_reason or "",
        "data_warnings": list(decision.warnings),
    }


# ── Endpoints ─────────────────────────────────────────────────────────────────
@router.post("/predict/{visit_id}", response_model=Recommendation)
def rerun_prediction(visit_id: str, session: Session = Depends(get_db)):
    """Run (or re-run after new vitals) the full safety+ML pipeline for a visit."""
    return predict_visit(session, visit_id)


@router.get("/predictions/{visit_id}", response_model=list[PredictionRecord])
def prediction_history(visit_id: str, session: Session = Depends(get_db)):
    """Full prediction audit trail for a visit, oldest first."""
    visit = session.get(Visit, visit_id)
    if visit is None:
        raise HTTPException(status_code=404, detail=f"Unknown visit {visit_id}")
    rows = (
        session.query(TriagePrediction)
        .filter(TriagePrediction.visit_id == visit_id)
        .order_by(TriagePrediction.created_at.asc(), TriagePrediction.prediction_id.asc())
        .all()
    )
    return [
        PredictionRecord(
            prediction_id=p.prediction_id,
            triage_level=p.triage_level,
            department=p.department,
            red_flags=[f for f in (p.red_flags or "").split(";") if f],
            confidence=float(p.confidence) if p.confidence is not None else None,
            decided_by=p.decided_by,
            safety_reason=p.safety_reason,
            data_warnings=[w for w in (p.data_warnings or "").split(";") if w],
            is_abstain=bool(p.is_abstain),
            is_emergency=bool(p.is_emergency),
            created_at=p.created_at.isoformat() if p.created_at else "",
        )
        for p in rows
    ]
