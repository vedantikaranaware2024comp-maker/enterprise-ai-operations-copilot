"""SQLAlchemy engine and session helpers with read-only connection support."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, ensure_runtime_directories, get_settings
from app.database.models import Base

_ENGINE_CACHE: dict[str, Engine] = {}


def get_engine(settings: Optional[Settings] = None) -> Engine:
    """Create or return a cached SQLAlchemy engine."""
    cfg = settings or get_settings()
    ensure_runtime_directories(cfg)
    url = cfg.database_url
    if url in _ENGINE_CACHE:
        return _ENGINE_CACHE[url]

    connect_args = {}
    if url.startswith("sqlite:///"):
        connect_args = {"check_same_thread": False, "timeout": 15}

    engine = create_engine(url, connect_args=connect_args, future=True)

    if url.startswith("sqlite:///"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()

    _ENGINE_CACHE[url] = engine
    return engine


def init_db(settings: Optional[Settings] = None) -> Engine:
    """Initialize database schema tables."""
    engine = get_engine(settings)
    Base.metadata.create_all(bind=engine)
    return engine


@contextmanager
def get_session(settings: Optional[Settings] = None) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy session."""
    engine = get_engine(settings)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def get_read_only_connection(settings: Optional[Settings] = None):
    """Yield a driver-level read-only DB connection for reporting queries."""
    cfg = settings or get_settings()
    if cfg.database_url.startswith("sqlite:///"):
        db_path = Path(cfg.database_url.replace("sqlite:///", "", 1)).resolve()
        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=cfg.sql_query_timeout_seconds)
        conn.row_factory = sqlite3.Row
        try:
            yield ("sqlite", conn)
        finally:
            conn.close()
    else:
        engine = get_engine(cfg)
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            yield ("sqlalchemy", conn)
