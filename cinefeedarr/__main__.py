"""Command line: python -m cinefeedarr <command>. The build workflow only calls these commands.

fetch-db                    download the live database (needs BUILD_TOKEN); keeps the local one on failure
sync [--full | --refresh]   update the database from the sources and TMDB (incremental by default)
build [--allow-empty] [--no-packages]
                            render the site and bundle the Function into dist/
preview [--port 8000]       serve dist/ at http://localhost:8000, Function routes included
deploy [--dry-run]          upload dist/ to Azure Static Web Apps (needs SWA_DEPLOYMENT_TOKEN and Node.js)
init-db                     create or migrate the database and add the default presets
"""

from __future__ import annotations

import argparse
import logging
import sys

from sqlalchemy.orm import sessionmaker

from .config import get_settings


def _setup() -> None:
    from .db import init_db, session_scope
    from .presets import seed_presets

    init_db()
    with session_scope() as session:
        seed_presets(session)


def cmd_init_db(_args: argparse.Namespace) -> int:
    _setup()
    print("Database ready.")
    return 0


def cmd_fetch_db(args: argparse.Namespace) -> int:
    from .remote import FetchError, fetch_db

    try:
        path = fetch_db(get_settings())
    except FetchError as exc:
        print(f"fetch-db: {exc}", file=sys.stderr)
        if args.strict:
            return 1
        print("fetch-db: continuing with the local database; `sync` on an empty one reads the whole list.")
        return 0
    print(f"fetch-db: saved the live database to {path}")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    from .db import get_engine
    from .sync import SyncLocked, build_pipeline

    _setup()
    mode = "full" if args.full else ("refresh" if args.refresh else "incremental")
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    # Refresh remains source-free; incremental/full syncs process every
    # registered source by default.
    if mode == "refresh" and not args.source and not args.all_sources:
        pipeline = build_pipeline(factory, with_source=False)
        try:
            run = pipeline.run(mode)
        except SyncLocked:
            print("A sync is already running.", file=sys.stderr)
            return 2
        print(f"sync {mode}: {run.status} added={run.added} updated={run.updated} failed={run.failed}")
        if run.error:
            print(run.error, file=sys.stderr)
        return 0 if run.status == "ok" else 1

    from .source_registry import selected_sources

    names = ["letterboxd", "iffr"] if args.all_sources or not args.source else [args.source]
    try:
        adapters = selected_sources(get_settings(), names)
    except ValueError as exc:
        print(f"sync: {exc}", file=sys.stderr)
        return 2
    runner = build_pipeline(factory, sources=adapters)
    results = runner.run(mode)
    for result in results:
        run = result.run
        counts = f" added={run.added} updated={run.updated} failed={run.failed}" if run is not None else ""
        print(f"sync {mode} [{result.source}]: {result.status}{counts}")
        if result.error:
            print(result.error, file=sys.stderr)
    return 0 if all(result.status == "ok" for result in results) else 1


def cmd_build(args: argparse.Namespace) -> int:
    from .build import BuildError, build
    from .db import reset_engine, session_scope

    _setup()
    settings = get_settings()
    try:
        with session_scope() as session:
            report = build(
                session, settings, allow_empty=args.allow_empty, install_packages=not args.no_packages
            )
    except BuildError as exc:
        print(f"build: {exc}", file=sys.stderr)
        return 1
    finally:
        reset_engine()
    print(
        f"build: {report.pages} pages, {report.movies} films, {report.presets} lists; "
        f"database {report.db_bytes / 1_048_576:.1f} MB -> {report.out_dir}"
    )
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    from .preview import make_server

    settings = get_settings()
    try:
        server = make_server(settings.dist_dir, args.host, args.port, build_token=settings.build_token)
    except FileNotFoundError as exc:
        print(f"preview: {exc}", file=sys.stderr)
        return 1
    print(f"Serving {settings.dist_dir} at http://{args.host}:{args.port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_deploy(args: argparse.Namespace) -> int:
    from .build import BuildError
    from .remote import deploy

    try:
        return deploy(get_settings(), dry_run=args.dry_run)
    except BuildError as exc:
        print(f"deploy: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m cinefeedarr", description="CineFeedarr build commands")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init-db", help="create or migrate the database")
    p.set_defaults(func=cmd_init_db)

    p = sub.add_parser("fetch-db", help="download the live database")
    p.add_argument("--strict", action="store_true", help="exit with an error when the download fails")
    p.set_defaults(func=cmd_fetch_db)

    p = sub.add_parser("sync", help="update the database from the sources and TMDB")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--full", action="store_true", help="re-scan every page of the source list")
    g.add_argument("--refresh", action="store_true", help="only refresh TMDB data and apply overrides")
    select = p.add_mutually_exclusive_group()
    select.add_argument(
        "--source",
        choices=("letterboxd", "iffr"),
        help="sync only this source; default syncs all registered sources",
    )
    select.add_argument("--all-sources", action="store_true", help="explicitly sync all registered sources")
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("build", help="render the site into dist/")
    p.add_argument("--allow-empty", action="store_true", help="build even when no films are listed")
    p.add_argument(
        "--no-packages",
        action="store_true",
        help="skip installing the Function's packages (fine for preview, not for deploy)",
    )
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("preview", help="serve dist/ locally")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_preview)

    p = sub.add_parser("deploy", help="upload dist/ to Azure Static Web Apps")
    p.add_argument("--dry-run", action="store_true", help="print the deploy command instead of running it")
    p.set_defaults(func=cmd_deploy)

    args = parser.parse_args(argv)
    logging.basicConfig(
        level=get_settings().log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("alembic").setLevel(logging.WARNING)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
