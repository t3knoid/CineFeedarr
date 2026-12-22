"""Offline, repeatable Angelika collection membership backfill.

Usage: python -m cinefeedarr.backfill_memberships [--dry-run]
Requires the 0003_collection_memberships migration to be applied first.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .collection_membership import CollectionMembership, reconcile_memberships


@dataclass(frozen=True)
class BackfillReport:
    before: int
    after: int
    added: int
    removed: int
    updated: int
    dry_run: bool


def backfill_angelika(session: Session, *, dry_run: bool = True) -> BackfillReport:
    """Reconcile from local Letterboxd source records, with no network calls."""

    def snapshot():
        rows = session.scalars(
            select(CollectionMembership).where(
                CollectionMembership.collection == "angelika",
                CollectionMembership.source == "letterboxd",
            )
        ).all()
        return {r.external_id: r.movie_id for r in rows}

    # Isolate changes from the caller's unrelated pending work.
    if session.new or session.dirty or session.deleted:
        raise ValueError("Backfill requires a clean session")
    before = snapshot()
    try:
        reconcile_memberships(session, source="letterboxd", collection="angelika")
        after = snapshot()
        report = BackfillReport(
            before=len(before),
            after=len(after),
            added=len(after.keys() - before.keys()),
            removed=len(before.keys() - after.keys()),
            updated=sum(before[key] != after[key] for key in before.keys() & after.keys()),
            dry_run=dry_run,
        )
        if dry_run:
            session.rollback()
        else:
            session.commit()
        return report
    except Exception:
        session.rollback()
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill Angelika memberships from local SQLite source records"
    )
    parser.add_argument("--apply", action="store_true", help="Commit changes (default is dry-run)")
    args = parser.parse_args(argv)
    from sqlalchemy.orm import sessionmaker

    from .db import get_engine

    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as session:
        report = backfill_angelika(session, dry_run=not args.apply)
    print(
        f"Angelika backfill: before={report.before} after={report.after} "
        f"added={report.added} removed={report.removed} updated={report.updated} "
        f"mode={'dry-run' if report.dry_run else 'applied'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
