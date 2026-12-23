from urllib.parse import parse_qs, urlsplit

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from . import config


def build_engine(url: str | None = None) -> Engine:
    """Create a dialect-aware SQLAlchemy engine for SQLite or PostgreSQL."""
    resolved = config.normalize_database_url(url if url is not None else config.database_url())

    if config.is_sqlite_url(resolved):
        eng = create_engine(resolved, connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _enable_fk(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")

        return eng

    if config.is_postgres_url(resolved):
        connect_args: dict = {}
        query = parse_qs(urlsplit(resolved).query)
        if "sslmode" not in query and not config.is_local_db_host(resolved):
            connect_args["sslmode"] = config.db_sslmode()
        if config.db_disable_prepared_statements():
            connect_args["prepare_threshold"] = None

        if config.db_use_null_pool():
            return create_engine(resolved, poolclass=NullPool, connect_args=connect_args)

        return create_engine(
            resolved,
            pool_pre_ping=True,
            pool_size=config.db_pool_size(),
            max_overflow=config.db_max_overflow(),
            pool_timeout=config.db_pool_timeout(),
            pool_recycle=config.db_pool_recycle(),
            connect_args=connect_args,
        )

    return create_engine(resolved)


engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
