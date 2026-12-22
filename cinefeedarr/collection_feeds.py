"""Collection-scoped movie selection and Radarr feed rendering.

Uses the existing RSS and StevenLu JSON serializers. Does not change
legacy feed routes until their callers explicitly adopt these functions.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .collection_membership import CollectionMembership
from .feeds import render_rss, render_stevenlu_json
from .models import Movie


def movies_for_collection(session: Session, collection: str) -> list[Movie]:
    if not isinstance(collection, str) or not collection.strip():
        raise ValueError("collection is required")
    stmt = (
        select(Movie)
        .where(
            Movie.id.in_(
                select(CollectionMembership.movie_id).where(CollectionMembership.collection == collection)
            )
        )
        .where(Movie.tmdb_id.is_not(None), Movie.is_excluded.is_(False))
        .order_by(Movie.title, Movie.id)
    )
    return list(session.scalars(stmt))


def collection_rss(
    session: Session, collection: str, *, title: str, link: str, description: str, base_url: str, built=None
) -> str:
    return render_rss(
        movies_for_collection(session, collection),
        title=title,
        link=link,
        description=description,
        base_url=base_url,
        built=built,
    )


def collection_json(session: Session, collection: str) -> str:
    return render_stevenlu_json(movies_for_collection(session, collection))
