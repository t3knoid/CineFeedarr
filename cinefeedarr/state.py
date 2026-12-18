"""Key/value state in the app_state table: sync lock, catalog version and mean rating.

Kept apart from the sync pipeline so read-only code (the Function) doesn't import the scraper.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import insert, or_, update
from sqlalchemy.orm import Session

from .models import AppState, utcnow

LOCK_KEY = "sync_lock"
LOCK_STALE = timedelta(hours=3)
CATALOG_VERSION_KEY = "catalog_version"
MEAN_RATING_KEY = "catalog_mean_rating"


def get_state(session: Session, key: str) -> str | None:
    row = session.get(AppState, key)
    return row.value if row else None


def set_state(session: Session, key: str, value: str | None) -> None:
    row = session.get(AppState, key)
    if row is None:
        session.add(AppState(key=key, value=value))
    else:
        row.value = value


def acquire_lock(session: Session) -> bool:
    if session.get(AppState, LOCK_KEY) is None:
        session.execute(insert(AppState).values(key=LOCK_KEY, value=None).prefix_with("OR IGNORE"))
        session.commit()
    now = utcnow()
    stale = (now - LOCK_STALE).isoformat()
    result = session.execute(
        update(AppState)
        .where(AppState.key == LOCK_KEY, or_(AppState.value.is_(None), AppState.value < stale))
        .values(value=now.isoformat())
    )
    session.commit()
    return bool(getattr(result, "rowcount", 0) == 1)


def release_lock(session: Session) -> None:
    session.execute(update(AppState).where(AppState.key == LOCK_KEY).values(value=None))
    session.commit()
