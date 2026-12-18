"""
database.py
===========
SQLAlchemy ORM models + connection helpers for the HC-01 application database.

Tables (mirror database/schema.sql exactly):
    doctors, visits, vitals, triage_predictions, nurse_reviews, queue_records

Field provenance:
    * Dataset fields (visit_id, arrival_ts, age_*, sex, pregnant, arrival_mode,
      chief_complaint, known_conditions, current_medications, and the recorded
      vital columns) correspond to the organizer's intake CSVs.
    * Application fields (visit status, prediction provenance, nurse review
      actions, queue state, doctor availability) exist only in the live app.

This module supports BOTH PostgreSQL (production) and SQLite (local dev /
pytest) via the DATABASE_URL environment variable. Queue/priority logic in the
backend layer is database-agnostic.

Usage:
    from database.database import get_engine, get_session_factory, init_db
    engine = get_engine()            # postgres://... or sqlite:///opd_triage.db
    init_db(engine)                  # create all tables
    SessionLocal = get_session_factory(engine)
"""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index,
    Integer, Numeric, SmallInteger, Text, UniqueConstraint, create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

try:  # python-dotenv is optional in minimal environments
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # pragma: no cover
    pass


# ── Base ──────────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── doctors ───────────────────────────────────────────────────────────────────
class Doctor(Base):
    __tablename__ = "doctors"

    doctor_id:         Mapped[str]      = mapped_column(Text, primary_key=True,
                                                          default=lambda: str(uuid.uuid4()))
    full_name:         Mapped[str]      = mapped_column(Text, nullable=False)
    specialty:         Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # 'available' | 'in_consultation' | 'emergency_response' | 'unavailable'
    status:            Mapped[str]      = mapped_column(Text, nullable=False,
                                                        default="unavailable")
    current_visit_id:  Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                        default=_utcnow)
    created_at:        Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                        default=_utcnow)

    assigned_queue:    Mapped[list["QueueRecord"]] = relationship(
        back_populates="assigned_doctor")

    __table_args__ = (
        CheckConstraint(
            "status IN ('available','in_consultation','emergency_response','unavailable')",
            name="doctors_status_chk"),
    )


# ── visits ────────────────────────────────────────────────────────────────────
class Visit(Base):
    __tablename__ = "visits"

    visit_id:        Mapped[str] = mapped_column(Text, primary_key=True)
    # ---- dataset fields ----
    arrival_ts:      Mapped[datetime]        = mapped_column(DateTime(timezone=True))
    age_years:       Mapped[Optional[int]]   = mapped_column(Integer, nullable=True)
    age_months:      Mapped[Optional[int]]   = mapped_column(Integer, nullable=True)
    sex:             Mapped[Optional[str]]   = mapped_column(Text, nullable=True)
    pregnant:        Mapped[Optional[str]]   = mapped_column(Text, nullable=True)
    arrival_mode:    Mapped[Optional[str]]   = mapped_column(Text, nullable=True)
    chief_complaint: Mapped[Optional[str]]   = mapped_column(Text, nullable=True)
    known_conditions: Mapped[Optional[str]]  = mapped_column(Text, nullable=True)
    current_medications: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source:          Mapped[str] = mapped_column(Text, nullable=False, default="manual")
    # ---- application fields ----
    status:          Mapped[str] = mapped_column(Text, nullable=False, default="waiting")
    created_at:      Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    vitals:        Mapped[list["Vitals"]] = relationship(back_populates="visit",
                                                          cascade="all, delete-orphan")
    predictions:   Mapped[list["TriagePrediction"]] = relationship(
        back_populates="visit", cascade="all, delete-orphan")
    reviews:       Mapped[list["NurseReview"]] = relationship(
        back_populates="visit", cascade="all, delete-orphan")
    queue_record:  Mapped[Optional["QueueRecord"]] = relationship(
        back_populates="visit", cascade="all, delete-orphan", uselist=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('waiting','in_consultation','completed','needs_nurse_assessment')",
            name="visits_status_chk"),
        Index("idx_visits_arrival_ts", "arrival_ts"),
        Index("idx_visits_status", "status"),
    )


# ── vitals ────────────────────────────────────────────────────────────────────
class Vitals(Base):
    __tablename__ = "vitals"

    vitals_id:     Mapped[str] = mapped_column(Text, primary_key=True,
                                                default=lambda: str(uuid.uuid4()))
    visit_id:      Mapped[str] = mapped_column(ForeignKey("visits.visit_id",
                                                          ondelete="CASCADE"))
    # recorded (raw) values — NULL keeps missingness; app cleans on read
    bp_systolic:   Mapped[Optional[float]] = mapped_column(Numeric(5, 1), nullable=True)
    bp_diastolic:  Mapped[Optional[float]] = mapped_column(Numeric(5, 1), nullable=True)
    pulse_bpm:     Mapped[Optional[float]] = mapped_column(Numeric(5, 1), nullable=True)
    temp_c:        Mapped[Optional[float]] = mapped_column(Numeric(4, 1), nullable=True)
    spo2_pct:      Mapped[Optional[float]] = mapped_column(Numeric(4, 1), nullable=True)
    measured_at:   Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    entered_by:     Mapped[str] = mapped_column(Text, nullable=False, default="staff")
    is_reassessment: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    visit:         Mapped["Visit"] = relationship(back_populates="vitals")

    __table_args__ = (
        Index("idx_vitals_visit", "visit_id"),
        Index("idx_vitals_measured", "measured_at"),
    )


# ── triage_predictions ────────────────────────────────────────────────────────
class TriagePrediction(Base):
    __tablename__ = "triage_predictions"

    prediction_id: Mapped[str] = mapped_column(Text, primary_key=True,
                                                default=lambda: str(uuid.uuid4()))
    visit_id:      Mapped[str] = mapped_column(ForeignKey("visits.visit_id",
                                                          ondelete="CASCADE"))
    triage_level:  Mapped[int] = mapped_column(SmallInteger, nullable=False)
    department:    Mapped[str] = mapped_column(Text, nullable=False)
    red_flags:     Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    confidence:    Mapped[Optional[float]] = mapped_column(Numeric(4, 3), nullable=True)
    decided_by:     Mapped[str] = mapped_column(Text, nullable=False)
        # 'safety_engine' | 'ml_model' | 'abstain_rule'
    safety_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    data_warnings: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_abstain:    Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_emergency:  Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    model_version: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    visit:  Mapped["Visit"] = relationship(back_populates="predictions")
    reviews: Mapped[list["NurseReview"]] = relationship(back_populates="prediction")

    __table_args__ = (
        CheckConstraint("triage_level BETWEEN 1 AND 5", name="triage_level_chk"),
        Index("idx_pred_visit", "visit_id"),
    )


# ── nurse_reviews ──────────────────────────────────────────────────────────────
class NurseReview(Base):
    __tablename__ = "nurse_reviews"

    review_id:      Mapped[str] = mapped_column(Text, primary_key=True,
                                                default=lambda: str(uuid.uuid4()))
    visit_id:       Mapped[str] = mapped_column(ForeignKey("visits.visit_id",
                                                           ondelete="CASCADE"))
    prediction_id:  Mapped[Optional[str]] = mapped_column(
        ForeignKey("triage_predictions.prediction_id", ondelete="SET NULL"), nullable=True)
    action:         Mapped[str] = mapped_column(Text, nullable=False)
        # 'accept' | 'override' | 'reassess' | 'escalate' | 'note'
    overridden_level:    Mapped[Optional[int]] = mapped_column(SmallInteger, nullable=True)
    overridden_department: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    overridden_red_flags:  Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_notes:   Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_by:    Mapped[str] = mapped_column(Text, nullable=False)
    reviewed_at:    Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    visit:     Mapped["Visit"] = relationship(back_populates="reviews")
    prediction: Mapped[Optional["TriagePrediction"]] = relationship(
        back_populates="reviews")

    __table_args__ = (
        CheckConstraint(
            "action IN ('accept','override','reassess','escalate','note')",
            name="review_action_chk"),
        Index("idx_reviews_visit", "visit_id"),
    )


# ── queue_records ─────────────────────────────────────────────────────────────
class QueueRecord(Base):
    __tablename__ = "queue_records"

    queue_id:        Mapped[str] = mapped_column(Text, primary_key=True,
                                                  default=lambda: str(uuid.uuid4()))
    visit_id:        Mapped[str] = mapped_column(ForeignKey("visits.visit_id",
                                                            ondelete="CASCADE"),
                                                 unique=True)
    priority_level:  Mapped[int] = mapped_column(SmallInteger, nullable=False)
    sub_queue:       Mapped[str] = mapped_column(Text, nullable=False, default="main")
        # 'main' | 'needs_nurse_assessment'
    enqueued_at:     Mapped[datetime] = mapped_column(DateTime(timezone=True),
                                                      default=_utcnow)
    position_token:  Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    assigned_doctor_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("doctors.doctor_id", ondelete="SET NULL"), nullable=True)
    state:           Mapped[str] = mapped_column(Text, nullable=False, default="waiting")
        # 'waiting' | 'assigned' | 'in_consultation' | 'completed' | 'removed'
    reassessment_alert_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)
    dequeued_at:     Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True)

    visit:           Mapped["Visit"] = relationship(back_populates="queue_record")
    assigned_doctor: Mapped[Optional["Doctor"]] = relationship(
        back_populates="assigned_queue")

    __table_args__ = (
        CheckConstraint("priority_level BETWEEN 1 AND 5", name="queue_level_chk"),
        CheckConstraint(
            "state IN ('waiting','assigned','in_consultation','completed','removed')",
            name="queue_state_chk"),
        # Ordering index: priority first, FIFO within priority
        Index("idx_queue_order", "sub_queue", "priority_level", "enqueued_at"),
        Index("idx_queue_state", "state"),
    )


# ── Engine / session helpers ──────────────────────────────────────────────────
def _database_url() -> str:
    """Resolve DATABASE_URL; fall back to a local SQLite file for dev/tests."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        # SQLAlchemy 2.1+ defaults to psycopg (v3) for postgresql:// URLs.
        # Force psycopg2 by using postgresql+psycopg2:// scheme so the
        # deployment works with either psycopg2-binary or psycopg[binary].
        if url.startswith("postgresql://") and "+psycopg" not in url:
            url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
        elif url.startswith("postgres://") and "+psycopg" not in url:
            # Render/Heroku sometimes return postgres:// (without ql)
            url = url.replace("postgres://", "postgresql+psycopg2://", 1)
        return url
    # Dev fallback keeps the app runnable without PostgreSQL (used by pytest).
    return "sqlite:///./opd_triage_dev.db"


def get_engine(echo: bool = False):
    """Create an engine from DATABASE_URL (PostgreSQL or SQLite)."""
    url = _database_url()
    if url.startswith("sqlite"):
        # check_same_thread=False is required for FastAPI's threadpool usage
        engine = create_engine(url, echo=echo,
                               connect_args={"check_same_thread": False})
        # SQLite does not enforce foreign keys by default; enabling the pragma
        # makes ON DELETE CASCADE behave exactly as the PostgreSQL schema does.
        from sqlalchemy import event
        @event.listens_for(engine, "connect")
        def _fk_pragma(dbapi_conn, _record):  # noqa: ANN001
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
        return engine
    return create_engine(url, echo=echo, pool_pre_ping=True)


def get_session_factory(engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(engine) -> None:
    """Create all tables (idempotent)."""
    Base.metadata.create_all(engine)


@contextmanager
def session_scope(SessionLocal):
    """Transactional scope: commit on success, rollback on error."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ── Self-test ─────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import tempfile
    import os as _os

    print("database.py self-test (SQLite in-memory)")
    print("-" * 60)

    _os.environ.pop("DATABASE_URL", None)
    engine = create_engine("sqlite:///:memory:",
                           connect_args={"check_same_thread": False})
    init_db(engine)
    SessionLocal = get_session_factory(engine)

    with session_scope(SessionLocal) as s:
        # doctor
        doc = Doctor(full_name="Dr. A. Rao", specialty="General Medicine",
                     status="available")
        s.add(doc)

        # visit + vitals + prediction + review + queue record
        v = Visit(visit_id="OPD-TEST0001", arrival_ts=_utcnow(),
                  age_years=54, sex="M", pregnant="N",
                  arrival_mode="walk-in",
                  chief_complaint="chest pain since morning, sweating",
                  known_conditions="T2DM",
                  current_medications="glimepiride 1mg",
                  source="manual", status="waiting")
        s.add(v)
        s.flush()

        vit = Vitals(visit_id=v.visit_id, bp_systolic=150, bp_diastolic=90,
                     pulse_bpm=120, temp_c=36.9, spo2_pct=95)
        pred = TriagePrediction(visit_id=v.visit_id, triage_level=2,
                                department="Emergency/Casualty",
                                red_flags="RF_CHEST_PAIN_CARDIAC",
                                confidence=0.95, decided_by="safety_engine",
                                is_emergency=True)
        s.add_all([vit, pred]); s.flush()

        rev = NurseReview(visit_id=v.visit_id, prediction_id=pred.prediction_id,
                          action="accept", reviewed_by="nurse1",
                          review_notes="Agreed, sent to casualty")
        qr = QueueRecord(visit_id=v.visit_id, priority_level=2,
                         sub_queue="main", position_token=1,
                         assigned_doctor_id=doc.doctor_id, state="waiting")
        s.add_all([rev, qr])

    with session_scope(SessionLocal) as s:
        n_docs   = s.query(Doctor).count()
        n_visits = s.query(Visit).count()
        n_vitals = s.query(Vitals).count()
        n_preds  = s.query(TriagePrediction).count()
        n_revs   = s.query(NurseReview).count()
        n_queue  = s.query(QueueRecord).count()
        print(f"  doctors={n_docs} visits={n_visits} vitals={n_vitals} "
              f"predictions={n_preds} reviews={n_revs} queue={n_queue}")

        v = s.get(Visit, "OPD-TEST0001")
        assert v is not None and len(v.vitals) == 1 and len(v.predictions) == 1
        assert v.queue_record.priority_level == 2
        assert v.predictions[0].reviews[0].action == "accept"
        assert v.vitals[0].visit.visit_id == v.visit_id     # backrefs work
        # cascade check
        s.delete(v)

    with session_scope(SessionLocal) as s:
        assert s.query(Visit).count() == 0
        assert s.query(Vitals).count() == 0
        assert s.query(TriagePrediction).count() == 0
        assert s.query(NurseReview).count() == 0
        assert s.query(QueueRecord).count() == 0
        print("  cascade delete verified (children removed with visit)")

    assert (n_docs, n_visits, n_vitals, n_preds, n_revs, n_queue) == (1, 1, 1, 1, 1, 1)
    print()
    print("All database self-tests PASSED.")
