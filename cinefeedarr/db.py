"""Database engine and session handling (SQLAlchemy 2.x and SQLite)."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from .config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _ensure_sqlite_dir(url: str) -> None:
    if url.startswith("sqlite:///") and ":memory:" not in url:
        path = url.removeprefix("sqlite:///")
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)


def make_engine(url: str) -> Engine:
    _ensure_sqlite_dir(url)
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()

    return engine


def read_only_engine(path: str | Path) -> Engine:
    """Open a bundled database read-only and immutable (the Function's file system is read-only)."""
    uri = Path(path).resolve().as_uri() + "?mode=ro&immutable=1"
    return create_engine(
        "sqlite://",
        creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False),
        poolclass=QueuePool,  # "sqlite://" alone would pick the in-memory pool
    )


_engine_file_id: tuple[int, int] | None = None


def _sqlite_file_id(url: str) -> tuple[int, int] | None:
    if not url.startswith("sqlite:///") or ":memory:" in url:
        return None
    try:
        st = os.stat(url.removeprefix("sqlite:///"))
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def get_engine() -> Engine:
    global _engine, _SessionLocal, _engine_file_id
    url = get_settings().database_url
    if _engine is not None and _engine_file_id is not None:
        # The SQLite file was replaced (fetch-db): reconnect to the new file.
        current = _sqlite_file_id(url)
        if current is not None and current != _engine_file_id:
            _engine.dispose()
            _engine = None
    if _engine is None:
        _engine = make_engine(url)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
        with _engine.connect():
            pass  # creates the file so its identity can be recorded
        _engine_file_id = _sqlite_file_id(url)
    return _engine


def reset_engine() -> None:
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def init_db() -> None:
    """Bring the schema up to date with Alembic migrations (every command that opens the database runs this)."""
    from alembic import command
    from alembic.config import Config

    from . import models  # noqa: F401  (register tables)

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    engine = get_engine()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


@contextmanager
def session_scope() -> Iterator[Session]:
    get_engine()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
