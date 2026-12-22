"""Source-provenance-aware collection membership for CineFeedarr."""

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .db import Base
from .models import SourceRecord
from .source_collections import iffr_collection_slug


class CollectionMembership(Base):
    __tablename__ = "collection_memberships"
    __table_args__ = (
        UniqueConstraint("collection", "source", "external_id", name="uq_collection_source_external"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    external_id: Mapped[str] = mapped_column(String(500), nullable=False)
    movie_id: Mapped[int] = mapped_column(ForeignKey("movies.id"), nullable=False, index=True)


def reconcile_memberships(session: Session, *, source: str, collection: str) -> None:
    """Mirror verified source links, removing only this source's stale membership."""
    if not source or not collection:
        raise ValueError("source and collection are required")
    records = session.scalars(select(SourceRecord).where(SourceRecord.source == source)).all()
    active = {r.external_id: r.movie_id for r in records if r.movie_id is not None and r.status == "matched"}
    existing = session.scalars(
        select(CollectionMembership).where(
            CollectionMembership.source == source, CollectionMembership.collection == collection
        )
    ).all()
    by_id = {row.external_id: row for row in existing}
    for row in existing:
        if row.external_id not in active:
            session.delete(row)
        else:
            row.movie_id = active[row.external_id]
    for external_id, movie_id in active.items():
        if external_id not in by_id:
            session.add(
                CollectionMembership(
                    collection=collection, source=source, external_id=external_id, movie_id=movie_id
                )
            )
    session.flush()


def reconcile_source_memberships(session: Session, *, source: str, collection: str) -> None:
    """Reconcile aggregate and source-specific collection memberships."""
    reconcile_memberships(session, source=source, collection=collection)
    if source == "iffr":
        reconcile_iffr_section_memberships(session)


def reconcile_iffr_section_memberships(session: Session) -> None:
    records = session.scalars(select(SourceRecord).where(SourceRecord.source == "iffr")).all()
    active = {
        record.external_id: record.movie_id
        for record in records
        if record.movie_id is not None and record.status == "matched"
    }
    desired: dict[str, set[str]] = {}
    for record in records:
        if record.external_id not in active:
            continue
        payload = record.payload_json or {}
        years = payload.get("festival_years") or [payload.get("festival_year")]
        sections = payload.get("festival_sections") or [payload.get("festival_section")]
        collections: set[str] = set()
        for year in years:
            for section in sections:
                try:
                    collections.add(iffr_collection_slug(year, section))
                except ValueError:
                    continue
        desired[record.external_id] = collections

    existing = session.scalars(
        select(CollectionMembership).where(
            CollectionMembership.source == "iffr",
            CollectionMembership.collection.like("iffr-%"),
        )
    ).all()
    by_key = {(row.collection, row.external_id): row for row in existing}
    for row in existing:
        if row.collection not in desired.get(row.external_id, set()):
            session.delete(row)
        else:
            row.movie_id = active[row.external_id]
    for external_id, collections in desired.items():
        for collection in collections:
            if (collection, external_id) not in by_key:
                session.add(
                    CollectionMembership(
                        collection=collection,
                        source="iffr",
                        external_id=external_id,
                        movie_id=active[external_id],
                    )
                )
    session.flush()
