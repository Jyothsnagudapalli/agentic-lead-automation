"""Database engine, session factory, and initialization helpers."""

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.database.tables import Base


def build_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, future=True)


engine = build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def _migrate_audit_logs(target_engine: Engine) -> None:
    """Safely add model/prompt audit columns to an existing SQLite audit_logs table."""
    with target_engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(audit_logs)")).fetchall()
        }
        for col_name, col_type in [
            ("model_name", "VARCHAR(128)"),
            ("prompt_version", "VARCHAR(32)"),
            ("qualification_mode", "VARCHAR(32)"),
        ]:
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE audit_logs ADD COLUMN {col_name} {col_type}"))


def init_db(target_engine: Engine | None = None) -> None:
    """Create all database tables and apply safe additive column migrations."""
    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    if eng.dialect.name == "sqlite":
        _migrate_audit_logs(eng)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session with rollback safety."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
