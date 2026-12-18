"""Alembic environment. The database URL comes from the app settings (DATABASE_URL)."""

from __future__ import annotations

from alembic import context

from cinefeedarr import models  # noqa: F401  (register tables)
from cinefeedarr.db import Base, get_engine

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    from cinefeedarr.config import get_settings

    context.configure(
        url=get_settings().database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = context.config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        return
    with get_engine().connect() as conn:
        context.configure(connection=conn, target_metadata=target_metadata, render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()
        conn.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
