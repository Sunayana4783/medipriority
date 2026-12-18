"""
dependencies.py — shared FastAPI dependency for DB sessions.

Binds to the SessionFactory stored on app.state by main.py's lifespan.
All routers use `get_db` so every request runs in its own session.
"""
from __future__ import annotations

from fastapi import Request


def get_db(request: Request):
    SessionLocal = request.app.state.SessionLocal
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
