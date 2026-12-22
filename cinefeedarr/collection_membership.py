"""Source-provenance-aware collection membership for CineFeedarr."""
from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column
from .db import Base
from .models import SourceRecord


class CollectionMembership(Base):
    __tablename__ = 'collection_memberships'
    __table_args__ = (UniqueConstraint('collection', 'source', 'external_id', name='uq_collection_source_external'),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection: Mapped[str] = mapped_column(String(100), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    external_id: Mapped[str] = mapped_column(String(500), nullable=False)
    movie_id: Mapped[int] = mapped_column(ForeignKey('movies.id'), nullable=False, index=True)


def reconcile_memberships(session: Session, *, source: str, collection: str) -> None:
    """Mirror verified source links, removing only this source's stale membership."""
    if not source or not collection:
        raise ValueError('source and collection are required')
    records = session.scalars(select(SourceRecord).where(SourceRecord.source == source)).all()
    active = {r.external_id: r.movie_id for r in records if r.movie_id is not None and r.status == 'matched'}
    existing = session.scalars(select(CollectionMembership).where(
        CollectionMembership.source == source, CollectionMembership.collection == collection
    )).all()
    by_id = {row.external_id: row for row in existing}
    for row in existing:
        if row.external_id not in active:
            session.delete(row)
        else:
            row.movie_id = active[row.external_id]
    for external_id, movie_id in active.items():
        if external_id not in by_id:
            session.add(CollectionMembership(collection=collection, source=source,
                                             external_id=external_id, movie_id=movie_id))
    session.flush()
