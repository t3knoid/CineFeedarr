"""Persistent, source-scoped, explicitly reviewed TMDB approvals."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base


class MatchApproval(Base):
    __tablename__ = "match_approvals"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_match_approval_source_external"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str] = mapped_column(String(512), nullable=False)
    tmdb_id: Mapped[int] = mapped_column(Integer, nullable=False)
    approved_by: Mapped[str] = mapped_column(String(128), nullable=False)
    approved_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def approve(
    session: Session, *, source: str, external_id: str, tmdb_id: int, approved_by: str
) -> MatchApproval:
    if not all(isinstance(x, str) and x.strip() for x in (source, external_id, approved_by)):
        raise ValueError("source, external_id and approved_by are required")
    if isinstance(tmdb_id, bool) or not isinstance(tmdb_id, int) or tmdb_id <= 0:
        raise ValueError("tmdb_id must be a positive integer")
    item = session.scalar(
        select(MatchApproval).where(MatchApproval.source == source, MatchApproval.external_id == external_id)
    )
    if item is None:
        item = MatchApproval(source=source, external_id=external_id)
        session.add(item)
    item.tmdb_id = tmdb_id
    item.approved_by = approved_by
    item.approved_at = datetime.now(UTC).replace(tzinfo=None)
    session.flush()
    return item


def revoke(session: Session, *, source: str, external_id: str) -> bool:
    item = session.scalar(
        select(MatchApproval).where(MatchApproval.source == source, MatchApproval.external_id == external_id)
    )
    if item is None:
        return False
    session.delete(item)
    session.flush()
    return True
