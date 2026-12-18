"""
main.py — FastAPI application entry point for the HC-01 OPD Triage Assistant.

Run from teamID_H1/FULL_CODE:
    uvicorn backend.main:app --reload --port 8000

Endpoints are split across modules:
    patient_routes.py     — staff intake + patient info
    prediction_routes.py  — ML/safety predictions
    nurse_review.py       — nurse accept/override/reassess + notes
    queue_manager.py      — priority queue, doctor availability, call-next

Safety note: this is a decision-support prototype on synthetic data.
The nurse remains responsible for the final clinical decision.
"""
from __future__ import annotations

import sys
from pathlib import Path

_FC = Path(__file__).resolve().parent.parent
if str(_FC) not in sys.path:
    sys.path.insert(0, str(_FC))

# Load .env from backend/ directory before anything else
from dotenv import load_dotenv as _load_dotenv
_load_dotenv(Path(__file__).parent / ".env")

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database.database import (
    Base, Doctor, get_engine, get_session_factory, init_db,
    session_scope,
)
from backend.patient_routes import router as patient_router
from backend.prediction_routes import router as prediction_router
from backend.nurse_review import router as review_router
from backend.queue_manager import router as queue_router


def _seed_doctors(SessionLocal) -> None:
    """Create the two OPD doctors if the roster is empty (demo seed)."""
    with session_scope(SessionLocal) as s:
        if s.query(Doctor).count() == 0:
            s.add(Doctor(full_name="Dr. A. Rao", specialty="General Medicine",
                         status="unavailable"))
            s.add(Doctor(full_name="Dr. S. Menon", specialty="General Medicine",
                         status="unavailable"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = get_engine()
    init_db(engine)
    app.state.engine = engine
    app.state.SessionLocal = get_session_factory(engine)
    _seed_doctors(app.state.SessionLocal)
    yield
    engine.dispose()


app = FastAPI(
    title="HC-01 OPD Triage Assistant",
    description=(
        "Staff-based intake, safety-first triage prediction, nurse review, "
        "and priority queue management for an overloaded government OPD. "
        "Synthetic-data prototype; clinician-assisting, not clinician-replacing."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
        "https://medipriority-frontend.onrender.com",
        "https://medipriority-frontend1.onrender.com",
        "https://medipriority.onrender.com",
        os.environ.get("FRONTEND_URL", "*"),
    ],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(patient_router)
app.include_router(prediction_router)
app.include_router(review_router)
app.include_router(queue_router)


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "service": "hc01-opd-triage",
        "time": datetime.now(timezone.utc).isoformat(),
        "disclaimer": "Synthetic-data clinical decision-support prototype. "
                      "Not for real patient care.",
    }
