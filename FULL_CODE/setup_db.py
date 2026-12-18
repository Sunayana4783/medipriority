#!/usr/bin/env python3
"""
setup_db.py
===========
Run once after setting DATABASE_URL to create all tables in PostgreSQL
(or SQLite for local dev).

Usage:
    # 1. Set your connection string in backend/.env  OR  as an env var:
    #    set DATABASE_URL=postgresql://user:pass@host:5432/dbname
    #
    # 2. Run from FULL_CODE/:
    #    py -3 setup_db.py

Creates all 6 tables:  doctors, visits, vitals, triage_predictions,
                        nurse_reviews, queue_records

Also seeds two default doctors if the doctors table is empty.
Idempotent — safe to run multiple times.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / "backend" / ".env")

from database.database import (
    Doctor, get_engine, get_session_factory, init_db, session_scope,
)
import os

def main():
    db_url = os.environ.get("DATABASE_URL", "sqlite:///./opd_triage_dev.db")
    print(f"Connecting to: {db_url[:40]}{'...' if len(db_url)>40 else ''}")

    engine = get_engine()
    print("Creating tables...")
    init_db(engine)
    print("  ✓ All 6 tables ready (doctors, visits, vitals,")
    print("    triage_predictions, nurse_reviews, queue_records)")

    # Seed doctors if empty
    SessionLocal = get_session_factory(engine)
    with session_scope(SessionLocal) as s:
        if s.query(Doctor).count() == 0:
            s.add(Doctor(full_name="Dr. A. Rao",   specialty="General Medicine", status="unavailable"))
            s.add(Doctor(full_name="Dr. S. Menon", specialty="General Medicine", status="unavailable"))
            print("  ✓ Seeded 2 default doctors")
        else:
            n = s.query(Doctor).count()
            print(f"  ✓ Doctors already exist ({n} on roster)")

    db_type = "PostgreSQL" if "postgresql" in db_url else "SQLite"
    print(f"\nDatabase setup complete ({db_type}).")
    print("You can now start the backend:")
    print("  uvicorn backend.main:app --port 8000 --reload")


if __name__ == "__main__":
    main()
