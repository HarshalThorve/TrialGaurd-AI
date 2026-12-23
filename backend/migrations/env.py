"""Alembic migration environment wired to TrialGuard AI dual-dialect config and ORM metadata."""

from __future__ import annotations

import os
from pathlib import Path
import sys

from alembic import context

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import database, models  # noqa: E402

target_metadata = models.Base.metadata


def _resolved_url() -> str:
    return app_config.normalize_database_url(os.getenv("DATABASE_URL", "") or app_config.database_url())


def run_migrations_offline() -> None:
    """Render SQL migrations without establishing a live database connection."""
    url = _resolved_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        render_as_batch=app_config.is_sqlite_url(url),
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations against a live database engine using single-use connections."""
    url = _resolved_url()
    is_sqlite = app_config.is_sqlite_url(url)
    if app_config.is_postgres_url(url):
        os.environ.setdefault("DB_NULL_POOL", "true")
    connectable = database.build_engine(url)
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                render_as_batch=is_sqlite,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
