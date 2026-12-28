"""SQLAlchemy engine factory and DB-error translation shared by the repositories."""

from __future__ import annotations

import functools
from collections.abc import Callable

from sqlalchemy import Engine, create_engine, select
from sqlalchemy.exc import SQLAlchemyError

from packages.core.errors import PersistenceError


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine with connection liveness checks enabled."""
    clean_url = database_url.strip()
    if not clean_url:
        raise ValueError("COMIXLAB_DATABASE_URL must be set when repository_backend=postgres")
    if clean_url.startswith("postgresql://"):
        clean_url = "postgresql+psycopg://" + clean_url[len("postgresql://") :]
    return create_engine(clean_url, pool_pre_ping=True)


def translate_db_errors[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Re-raise SQLAlchemy failures as the port-level PersistenceError."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return func(*args, **kwargs)
        except SQLAlchemyError as exc:
            raise PersistenceError(str(exc)) from exc

    return wrapper


@translate_db_errors
def ping_db(engine: Engine) -> None:
    """Execute a lightweight SELECT 1 probe (no raw SQL) against Postgres."""
    with engine.connect() as conn:
        conn.execute(select(1))
