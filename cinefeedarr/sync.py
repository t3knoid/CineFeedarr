"""Sync pipeline: fetch -> match -> orphans -> enrich -> overrides -> classify -> dates -> finish.

Every step is idempotent. A sync never deletes films: when a title drops off its source, its
engagement's last_seen_at simply stops advancing. The only rows it removes are orphans: movie rows
left by a failed match, with no source record and no TMDB data (see _remove_orphans).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from .classify import is_foreign, is_independent
from .config import Settings, get_settings
from .matching import TMDBMatchingService, persist_candidates
from .models import Engagement, Genre, Movie, SourceRecord, SyncRun, utcnow
from .overrides import OverrideSpec, coerce, load_yaml_overrides
from .sources.base import SourceAdapter, SourceEntry
from .sources.source_normalization import normalize_entry
from .state import (  # noqa: F401  (re-exported for callers and tests)
    CATALOG_VERSION_KEY,
    MEAN_RATING_KEY,
    acquire_lock,
    get_state,
    release_lock,
    set_state,
)
from .tmdb import TMDBClient, TMDBError, TMDBMovie, TMDBNotFound

if TYPE_CHECKING:
    from .multi_source import MultiSourceRunner

log = logging.getLogger(__name__)

THEATER = "angelika-nyc"
CURRENT_WINDOW = timedelta(days=90)
# TMDB's terms limit how long its data may be cached (TMDB-1).
TMDB_MAX_AGE = timedelta(days=182)


class SyncLocked(RuntimeError):
    pass


@dataclass
class Resolution:
    """Outcome of matching one source record to TMDB."""

    tmdb_id: int | None
    confidence: str  # manual | letterboxd | imdb | search | none
    rating: float | None
    details: TMDBMovie | None = None  # already fetched while checking the id
    error: str = "no TMDB match"
    skip_details: bool = False
    pending: bool = False


# ---------------------------------------------------------------- enrichment


def _genre(session: Session, gid: int, name: str, cache: dict[int, Genre]) -> Genre:
    if gid in cache:
        return cache[gid]
    g = session.get(Genre, gid)
    if g is None:
        g = Genre(id=gid, name=name)
        session.add(g)
    cache[gid] = g
    return g


def apply_tmdb(session: Session, movie: Movie, tm: TMDBMovie, genre_cache: dict[int, Genre]) -> None:
    movie.tmdb_id = tm.tmdb_id
    movie.imdb_id = tm.imdb_id
    movie.title = tm.title or movie.title
    movie.original_title = tm.original_title
    movie.year = tm.year or movie.year
    movie.release_date = tm.release_date
    movie.us_release_date = tm.us_release_date
    movie.original_language = tm.original_language
    movie.origin_countries = tm.origin_countries
    movie.production_companies = tm.production_companies
    movie.keywords = tm.keywords
    movie.runtime = tm.runtime
    movie.overview = tm.overview
    movie.poster_path = tm.poster_path
    movie.tmdb_rating = tm.vote_average
    movie.tmdb_votes = tm.vote_count
    movie.popularity = tm.popularity
    movie.genres = [_genre(session, gid, name, genre_cache) for gid, name in tm.genres]
    movie.enriched_at = utcnow()


def clear_tmdb(movie: Movie) -> None:
    for field in (
        "original_title",
        "release_date",
        "us_release_date",
        "original_language",
        "runtime",
        "overview",
        "poster_path",
        "tmdb_rating",
        "tmdb_votes",
        "popularity",
        "enriched_at",
    ):
        setattr(movie, field, None)
    movie.origin_countries = []
    movie.production_companies = []
    movie.keywords = []
    movie.genres = []
    if movie.source_title:
        movie.title, movie.year = movie.source_title, movie.source_year


def ensure_engagement(movie: Movie, source: str) -> Engagement:
    for e in movie.engagements:
        if e.theater == THEATER:
            e.last_seen_at = utcnow()
            return e
    e = Engagement(theater=THEATER, source=source)
    movie.engagements.append(e)
    return e


# ---------------------------------------------------------------- pipeline


class SyncPipeline:
    def __init__(
        self,
        session_factory: sessionmaker[Session] | Callable[[], Session],
        source: SourceAdapter | None,
        tmdb: TMDBClient | None,
        settings: Settings | None = None,
    ):
        self.session_factory = session_factory
        self.source = source
        self.tmdb = tmdb
        self.settings = settings or get_settings()
        self.genre_cache: dict[int, Genre] = {}

    # -- public

    def run(self, mode: str = "incremental") -> SyncRun:
        """mode: incremental | full | refresh (TMDB refresh + overrides only)."""
        session = self.session_factory()
        self.genre_cache = {}  # Genre rows are bound to this run's session
        try:
            if not acquire_lock(session):
                raise SyncLocked("a sync is already running")
            run = SyncRun(source=self.source.name if self.source else "none", mode=mode)
            session.add(run)
            session.commit()
            try:
                if mode in ("incremental", "full") and self.source is not None:
                    self._fetch(session, run, mode)
                    self._match(session, run)
                    # Reconcile only this source after matching; never touch other collections.
                    if self.source is not None:
                        from .collection_membership import reconcile_source_memberships
                        from .source_collections import collection_for_source

                        collection = collection_for_source(self.source.name)
                        reconcile_source_memberships(
                            session,
                            source=self.source.name,
                            collection=collection,
                        )
                        session.commit()
                self._remove_orphans(session)
                self._refresh(session, run)
                self._expire_stale(session)
                self._classify_and_date(session)
                self._apply_overrides(session)
                self._finish(session)
                run.status = "ok"
            except Exception as exc:  # keep last good data; record the failure
                session.rollback()
                log.exception("sync failed")
                run = session.merge(run)
                run.status = "failed"
                run.error = f"{type(exc).__name__}: {exc}"[:2000]
            run.finished_at = utcnow()
            session.commit()
            return run
        finally:
            try:
                release_lock(session)
            finally:
                session.close()

    # -- steps

    def _fetch(self, session: Session, run: SyncRun, mode: str) -> None:
        assert self.source is not None
        known = set(
            session.scalars(select(SourceRecord.external_id).where(SourceRecord.source == self.source.name))
        )
        now = utcnow()
        seen = 0
        for raw_entry in self.source.iter_entries(mode, known):
            entry = normalize_entry(raw_entry)
            if entry.source != self.source.name:
                raise ValueError(f"source adapter {self.source.name!r} yielded source {entry.source!r}")
            seen += 1
            rec = session.scalar(
                select(SourceRecord).where(
                    SourceRecord.source == entry.source, SourceRecord.external_id == entry.external_id
                )
            )
            if rec is None:
                rec = SourceRecord(
                    source=entry.source,
                    external_id=entry.external_id,
                    raw_title=entry.title,
                    raw_year=entry.year,
                    payload_json=entry.payload,
                )
                session.add(rec)
                known.add(entry.external_id)
            else:
                rec.raw_title, rec.raw_year = entry.title, entry.year
                rec.payload_json = {**(rec.payload_json or {}), **entry.payload}
                rec.last_seen_at = now
                if rec.movie_id:
                    movie = session.get(Movie, rec.movie_id)
                    if movie is not None:
                        ensure_engagement(movie, entry.source)
            if seen % 100 == 0:
                session.commit()
        session.commit()
        log.info("fetched %s entries from %s", seen, self.source.name)

    def _forced_matches(self, session: Session) -> dict[str, int]:
        return {
            o.external_id: int(o.tmdb_id)
            for o in load_yaml_overrides(self.settings.seed_overrides_path)
            if o.action == "force_match" and o.external_id and o.tmdb_id
        }

    def _match(self, session: Session, run: SyncRun) -> None:
        assert self.source is not None
        forced = self._forced_matches(session) if self.source.name == "letterboxd" else {}
        if self.source.name == "letterboxd":
            records = list(
                session.scalars(
                    select(SourceRecord).where(
                        SourceRecord.source == self.source.name,
                        or_(
                            SourceRecord.status == "unmatched",
                            SourceRecord.external_id.in_(list(forced)),
                        ),
                    )
                )
            )
        else:
            records = list(
                session.scalars(select(SourceRecord).where(SourceRecord.source == self.source.name))
            )
        log.info("matching %s records", len(records))
        for i, rec in enumerate(records, 1):
            try:
                self._match_one(session, rec, forced.get(rec.external_id), run)
            except TMDBError as exc:
                if "API key" in str(exc):
                    raise
                rec.error = str(exc)[:1000]
                run.failed += 1
            except Exception as exc:  # network glitches etc.: leave unmatched for the next run
                if self.source is not None and self.source.name != "letterboxd":
                    raise
                log.warning("match failed for %s: %s", rec.external_id, exc)
                rec.error = f"{type(exc).__name__}: {exc}"[:1000]
                run.failed += 1
            if i % 25 == 0:
                session.commit()
        session.commit()

    def _needs_details(self, session: Session, tmdb_id: int) -> bool:
        """True when matching this id will fetch its TMDB details: no enriched movie has it yet."""
        if self.tmdb is None:
            return False
        movie = session.scalar(select(Movie).where(Movie.tmdb_id == tmdb_id))
        return movie is None or movie.enriched_at is None

    def _resolve_tmdb_id(self, session: Session, rec: SourceRecord) -> Resolution:
        """Letterboxd's TMDB id, then TMDB find by IMDb id, then title-and-year search.

        A Letterboxd id that TMDB answers 404 for (deleted or merged there) falls through to the
        IMDb and search steps instead of failing the record on every sync."""
        assert self.source is not None
        entry = SourceEntry(rec.source, rec.external_id, rec.raw_title, rec.raw_year, rec.payload_json or {})
        hint = self.source.match_hint(entry)
        stale_id: int | None = None
        if hint.tmdb_id:
            if not self._needs_details(session, hint.tmdb_id):
                return Resolution(hint.tmdb_id, "letterboxd", hint.rating)
            assert self.tmdb is not None
            try:
                details = self.tmdb.movie(hint.tmdb_id)
            except TMDBNotFound:
                stale_id = hint.tmdb_id
                log.warning(
                    "Letterboxd's TMDB id %s for %s doesn't exist on TMDB; trying IMDb id and search",
                    stale_id,
                    rec.external_id,
                )
            else:
                return Resolution(hint.tmdb_id, "letterboxd", hint.rating, details)
        if self.tmdb is None:
            return Resolution(None, "none", hint.rating)
        if hint.imdb_id:
            tid = self.tmdb.find_by_imdb(hint.imdb_id)
            if tid:
                return Resolution(tid, "imdb", hint.rating)
        tid = self.tmdb.search(rec.raw_title, rec.raw_year)
        if tid:
            return Resolution(tid, "search", hint.rating)
        error = "no TMDB match"
        if stale_id is not None:
            imdb = f"IMDb id {hint.imdb_id}" if hint.imdb_id else "IMDb id (none on the page)"
            error = f"Letterboxd's TMDB id {stale_id} not found on TMDB; no match by {imdb} or title search"
        return Resolution(None, "search", hint.rating, error=error)

    def _match_one(self, session: Session, rec: SourceRecord, forced_id: int | None, run: SyncRun) -> None:
        if forced_id:
            res = Resolution(forced_id, "manual", None)
        elif self.source is not None and self.source.name != "letterboxd":
            res = self._resolve_approved_source(session, rec)
        else:
            res = self._resolve_tmdb_id(session, rec)
        tmdb_id, confidence, lb_rating = res.tmdb_id, res.confidence, res.rating
        if lb_rating is not None:
            rec.payload_json = {**(rec.payload_json or {}), "letterboxd_rating": lb_rating}
        if not tmdb_id:
            rec.status = "unmatched"
            rec.error = res.error
            if not res.pending:
                run.failed += 1
            return
        # Fetch TMDB details before creating any row, so an id TMDB doesn't know leaves nothing behind.
        details = res.details
        if details is None and not res.skip_details and self._needs_details(session, tmdb_id):
            assert self.tmdb is not None
            details = self.tmdb.movie(tmdb_id)
        if details is not None and details.tmdb_id != tmdb_id:
            raise ValueError(f"TMDB returned id {details.tmdb_id} for requested id {tmdb_id}")
        movie = session.scalar(select(Movie).where(Movie.tmdb_id == tmdb_id))
        created = movie is None
        if movie is None:
            movie = Movie(tmdb_id=tmdb_id, title=rec.raw_title, year=rec.raw_year)
            session.add(movie)
        if not movie.source_title:
            movie.source_title, movie.source_year = rec.raw_title, rec.raw_year
        # Re-pointing a force_match: detach the record from its previous movie.
        rec.movie_id = None
        session.flush()
        if rec.source == "letterboxd" and not movie.letterboxd_slug:
            clash = session.scalar(select(Movie).where(Movie.letterboxd_slug == rec.external_id))
            if clash is not None and clash.id != movie.id:
                clash.letterboxd_slug = None
                session.flush()
            movie.letterboxd_slug = rec.external_id
            movie.letterboxd_id = (rec.payload_json or {}).get("letterboxd_id")
        if lb_rating is not None:
            movie.letterboxd_rating = lb_rating
        movie.match_confidence = confidence
        ensure_engagement(movie, rec.source)
        if details is not None:
            apply_tmdb(session, movie, details, self.genre_cache)
        session.flush()
        rec.movie_id = movie.id
        rec.status = "matched"
        rec.error = None
        if created:
            run.added += 1
        else:
            run.updated += 1

    def _resolve_approved_source(self, session: Session, rec: SourceRecord) -> Resolution:
        """Resolve exact source ids or discover review candidates without auto-approval."""
        assert self.source is not None
        from .match_approvals import MatchApproval

        approval = session.scalar(
            select(MatchApproval).where(
                MatchApproval.source == rec.source,
                MatchApproval.external_id == rec.external_id,
            )
        )
        if approval is not None:
            approved_id = approval.tmdb_id
            if isinstance(approved_id, bool) or not isinstance(approved_id, int) or approved_id <= 0:
                raise ValueError("Approved TMDB IDs must be positive integers")
            movie = session.scalar(select(Movie).where(Movie.tmdb_id == approved_id))
            if movie is not None:
                return Resolution(approved_id, "manual", None, skip_details=True)
            if self.tmdb is None:
                rec.movie_id = None
                rec.status = "unmatched"
                rec.error = "approved TMDB ID not yet present in catalog"
                return Resolution(None, "none", None, error=rec.error, pending=True)
            try:
                details = self.tmdb.movie(approved_id)
            except TMDBNotFound:
                rec.movie_id = None
                rec.status = "unmatched"
                rec.error = "approved TMDB ID not found or invalid"
                return Resolution(None, "none", None, error=rec.error, pending=True)
            if details.tmdb_id != approved_id:
                rec.movie_id = None
                rec.status = "unmatched"
                rec.error = "approved TMDB ID not found or invalid"
                return Resolution(None, "none", None, error=rec.error, pending=True)
            return Resolution(approved_id, "manual", None, details)

        entry = SourceEntry(
            rec.source,
            rec.external_id,
            rec.raw_title,
            rec.raw_year,
            rec.payload_json or {},
        )
        hint = self.source.match_hint(entry)
        if hint.tmdb_id:
            return Resolution(hint.tmdb_id, "source", hint.rating)
        if hint.imdb_id and self.tmdb is not None:
            tmdb_id = self.tmdb.find_by_imdb(hint.imdb_id)
            if tmdb_id:
                return Resolution(tmdb_id, "imdb", hint.rating)

        if self.tmdb is not None:
            service = TMDBMatchingService(self.tmdb)
            candidates = service.discover(entry)
            persist_candidates(session, entry, candidates)
            confident = service.confident_candidate(candidates)
            if confident is not None:
                return Resolution(confident.tmdb_id, "search", hint.rating)
        rec.movie_id = None
        rec.status = "unmatched"
        rec.error = "pending manual TMDB approval"
        return Resolution(None, "none", hint.rating, error=rec.error, pending=True)

    def _remove_orphans(self, session: Session) -> None:
        """Delete movie rows that a failed match left behind: never enriched, no source record linked,
        and not created by an override. Before matching checked ids with TMDB first, a Letterboxd id
        that TMDB answered 404 for left such a row, which then held the film's Letterboxd slug and
        failed every TMDB refresh. They were never films in the catalog, so DB-1 doesn't apply."""
        override_ids = {
            s.tmdb_id for s in load_yaml_overrides(self.settings.seed_overrides_path) if s.tmdb_id
        }
        linked = select(SourceRecord.movie_id).where(SourceRecord.movie_id.is_not(None))
        orphans = [
            m
            for m in session.scalars(
                select(Movie).where(
                    Movie.enriched_at.is_(None),
                    Movie.id.not_in(linked),
                    or_(Movie.match_confidence.is_(None), Movie.match_confidence != "manual"),
                )
            )
            if m.tmdb_id not in override_ids
        ]
        for movie in orphans:
            log.warning("removing orphan movie row %s (tmdb %s, never enriched)", movie.id, movie.tmdb_id)
            session.delete(movie)
        session.commit()

    def _refresh(self, session: Session, run: SyncRun) -> None:
        """Re-fetch TMDB data for the stalest films (ratings and votes drift over time)."""
        if self.tmdb is None:
            return
        cutoff = utcnow() - timedelta(hours=12)
        movies = list(
            session.scalars(
                select(Movie)
                .where(
                    Movie.tmdb_id.is_not(None), or_(Movie.enriched_at.is_(None), Movie.enriched_at < cutoff)
                )
                .order_by(Movie.enriched_at.is_not(None), Movie.enriched_at)
                .limit(self.settings.tmdb_refresh_batch)
            )
        )
        for i, movie in enumerate(movies, 1):
            try:
                assert movie.tmdb_id is not None
                apply_tmdb(session, movie, self.tmdb.movie(movie.tmdb_id), self.genre_cache)
                run.updated += 1
            except TMDBError as exc:
                if "API key" in str(exc):
                    raise
                log.warning("refresh failed for tmdb %s: %s", movie.tmdb_id, exc)
                run.failed += 1
            if i % 25 == 0:
                session.commit()
        session.commit()

    def _expire_stale(self, session: Session) -> None:
        """Clear TMDB data that couldn't be refreshed within TMDB_MAX_AGE (TMDB-1).

        The film drops out of the lists until a later refresh succeeds; ids and source facts stay.
        """
        cutoff = utcnow() - TMDB_MAX_AGE
        stale = list(session.scalars(select(Movie).where(Movie.enriched_at < cutoff)))
        for movie in stale:
            clear_tmdb(movie)
        if stale:
            log.warning(
                "cleared TMDB data for %s films not refreshed in %s days", len(stale), TMDB_MAX_AGE.days
            )
        session.commit()

    def _apply_overrides(self, session: Session) -> None:
        specs = load_yaml_overrides(self.settings.seed_overrides_path)
        session.execute(update(Movie).values(is_excluded=False))
        for spec in specs:
            try:
                self._apply_override(session, spec)
            except Exception as exc:
                log.warning("override %s failed: %s", spec, exc)
        session.commit()

    def _movie_for(self, session: Session, spec: OverrideSpec) -> Movie | None:
        if spec.tmdb_id:
            return session.scalar(select(Movie).where(Movie.tmdb_id == spec.tmdb_id))
        if spec.external_id:
            rec = session.scalar(select(SourceRecord).where(SourceRecord.external_id == spec.external_id))
            if rec is not None and rec.movie_id:
                return session.get(Movie, rec.movie_id)
        return None

    def _apply_override(self, session: Session, spec: OverrideSpec) -> None:
        if spec.action == "exclude":
            movie = self._movie_for(session, spec)
            if movie is not None:
                movie.is_excluded = True
            if spec.external_id:
                session.execute(
                    update(SourceRecord)
                    .where(SourceRecord.external_id == spec.external_id)
                    .values(status="ignored")
                )
        elif spec.action == "add":
            movie = self._movie_for(session, spec)
            if movie is None:
                movie = Movie(tmdb_id=spec.tmdb_id, title=f"TMDB {spec.tmdb_id}", match_confidence="manual")
                session.add(movie)
                if self.tmdb is not None:
                    assert spec.tmdb_id is not None
                    apply_tmdb(session, movie, self.tmdb.movie(spec.tmdb_id), self.genre_cache)
            ensure_engagement(movie, "manual")
        elif spec.action == "set_field":
            movie = self._movie_for(session, spec)
            if movie is None or spec.field is None:
                return
            if spec.field == "engagement_date":
                eng = ensure_engagement(movie, "manual")
                eng.engagement_date = date.fromisoformat(str(spec.value))
                eng.engagement_date_source = "manual"
            else:
                setattr(movie, spec.field, coerce(spec.field, spec.value))

    def _classify_and_date(self, session: Session) -> None:
        """Runs before overrides, so set_field overrides on these columns win."""
        indie, majors = self.settings.indie_distributor_list, self.settings.major_studio_list
        today = date.today()
        for movie in session.scalars(select(Movie)):
            movie.is_foreign = is_foreign(movie.original_language, movie.origin_countries or [])
            movie.is_independent = is_independent(
                movie.keywords or [], movie.production_companies or [], indie, majors
            )
            stand_in = movie.us_release_date or movie.release_date
            for eng in movie.engagements:
                if eng.engagement_date_source != "manual":
                    eng.engagement_date = stand_in
                    eng.engagement_date_source = (
                        "us_release" if movie.us_release_date else ("release" if movie.release_date else None)
                    )
                eng.is_current = bool(eng.engagement_date and today - eng.engagement_date <= CURRENT_WINDOW)
        session.commit()

    def _finish(self, session: Session) -> None:
        mean = session.scalar(
            select(func.avg(Movie.tmdb_rating)).where(Movie.tmdb_rating.is_not(None), Movie.tmdb_votes > 0)
        )
        set_state(session, MEAN_RATING_KEY, f"{mean:.4f}" if mean is not None else None)
        set_state(session, CATALOG_VERSION_KEY, datetime.now().isoformat(timespec="seconds"))
        session.commit()


def build_pipeline(
    session_factory,
    settings: Settings | None = None,
    with_source: bool = True,
    *,
    sources: dict[str, SourceAdapter] | None = None,
) -> SyncPipeline | MultiSourceRunner:
    """Legacy single-source by default; explicit sources opt into multi-source.

    IFFR is never enabled automatically. Callers must provide an approved
    source and matching policy before registering a new production source.
    """
    if sources is not None:
        from .multi_source import MultiSourceRunner

        if not sources:
            raise ValueError("sources must contain at least one adapter")
        if len(sources) != len({adapter.name for adapter in sources.values()}):
            raise ValueError("Duplicate source adapter names")
        if any(name != adapter.name for name, adapter in sources.items()):
            raise ValueError("Source registry keys must match adapter names")
        settings = settings or get_settings()
        tmdb = (
            TMDBClient(settings.tmdb_api_key, settings.user_agent, settings.tmdb_request_delay)
            if settings.tmdb_api_key
            else None
        )
        return MultiSourceRunner(
            {
                name: (lambda adapter=adapter: SyncPipeline(session_factory, adapter, tmdb, settings))
                for name, adapter in sources.items()
            }
        )
    from .sources.http import PoliteClient
    from .sources.letterboxd import LetterboxdListSource

    settings = settings or get_settings()
    source = None
    if with_source:
        client = PoliteClient(settings.user_agent, settings.letterboxd_request_delay)
        source = LetterboxdListSource(settings.letterboxd_list_url, client)
    tmdb = (
        TMDBClient(settings.tmdb_api_key, settings.user_agent, settings.tmdb_request_delay)
        if settings.tmdb_api_key
        else None
    )
    if tmdb is None:
        log.warning("TMDB_API_KEY not set: films will be matched via Letterboxd but not enriched")
    return SyncPipeline(session_factory, source, tmdb, settings)
